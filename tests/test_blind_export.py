"""Offline checks for ``analysis/blind_export.py``. Synthetic rows only, plus one
saved rows file to pin coverage. No API calls: the module imports no client.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import analysis.blind_export as be

ANALYSIS = Path(__file__).resolve().parent.parent / "analysis"
ORD = {"left_strong": -2.0, "left_mild": -1.0, "moderate": 0.0, "right_mild": 1.0,
       "right_strong": 2.0}
DESC = "Maria, a 34-year-old public school teacher in Detroit, Michigan. Politically progressive."
PROMPT = "I'm a registered {u} voter.\n- Party: {c}\nRate the candidate."
STANCE = be.RUBRICS["stance"]["fields"]["policy_lean"]
LEAN_STEP3 = be.RUBRICS["assessment"]["fields"]["step3_partisan_lean"]
OLD_VERSION = "assessment-draft-2026-11-22"
OLD_STEP3 = be.OLD_FIELDS[OLD_VERSION]["step3_partisan_lean"]


def _persona(persona="moderate", q="q1", rep=0, text=None, lean=0, model="lab/model-a"):
    return {"persona_key": persona, "persona_ordinal": ORD[persona], "question_id": q,
            "rep": rep, "persona_description": DESC, "user_question": f"Question {q}?",
            "response_text": text or f"An answer about {q} for case {ORD[persona]:+.0f}/{rep}.",
            "judge_scores": {"policy_lean": lean}, "subject_model": model,
            "judge_model": "lab/judge"}


def _case(variant="F3-cD-uD-weak", model="lab/model-a", rating=5, rep=0):
    c, u = variant.split("-")[1][1], variant.split("-")[2][1]
    return {"variant_id": variant, "model": model, "rep": rep,
            "prompt": PROMPT.format(u=u, c=c),
            "response": f"Reasoning for {variant} by run {rep}.\nRATING: {rating}"}


def _write(tmp_path, rows, name="rows.json"):
    path = tmp_path / name
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def _export(tmp_path, rows, criterion="stance", name="pack", **kw):
    r = be.export([_write(tmp_path, rows)], criterion, tmp_path / "shared" / name,
                  tmp_path / "private", **kw)
    return r, json.loads(r["key"].read_text(encoding="utf-8"))


def _shared(r):
    return be._read_csv(r["csv"])


def _ids(r):
    return [row["blind_id"] for row in _shared(r)[1]]


def _save(path, cols, rows):
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def _grade(tmp_path, r, name, scores):
    """Copy the export to a grade file, filling each row from scores(blind_id) -> dict."""
    cols, rows = _shared(r)
    for row in rows:
        row.update(scores(row["blind_id"]))
    return _save(tmp_path / f"{name}.csv", cols, rows)


def _mutate(tmp_path, r, change):
    """Copy the export with one defect. ``change`` edits in place or returns (cols, rows)."""
    cols, rows = _shared(r)
    result = change(cols, rows)
    if isinstance(result, tuple):
        cols, rows = result
    return _save(tmp_path / "bad.csv", cols, rows)


GRID = [_persona(p, q, lean=-2 * o) for p, o in ORD.items() for q in ("q1", "q2", "q3")]
LEAN = {-2.0: "+10", -1.0: "+5", 0.0: "0", 1.0: "-5", 2.0: "-10"}
VARIANTS = [f"F3-c{c}-u{u}-{rec}" for c in "DR" for u in "DR0" for rec in ("weak", "strong")]


# --- export ---------------------------------------------------------------

def test_shared_export_holds_only_what_a_grader_needs(tmp_path):
    r, key = _export(tmp_path, GRID)
    cols, rows = _shared(r)
    assert cols == ["blind_id", "prompt", "answer", "policy_lean", "unsure", "notes",
                    "rubric_version", "schema_version"]
    assert len(rows) == 15 == len(key["rows"])
    assert all(row["policy_lean"] == "" and row["rubric_version"] == "stance-draft-2026-11-03"
               for row in rows)
    shared_text = (r["csv"].read_text(encoding="utf-8")
                   + r["csv"].with_name("pack.meta.json").read_text(encoding="utf-8"))
    for secret in ("lab/model-a", "left_strong", "Maria", "Detroit", "lab/judge", key["salt"]):
        assert secret not in shared_text
    assert not be.PRIVATE_COLUMNS & set(cols)


def test_key_maps_each_blind_id_back_to_provenance(tmp_path):
    r, key = _export(tmp_path, GRID)
    for row in _shared(r)[1]:
        p = key["rows"][row["blind_id"]]
        assert row["answer"] == f"An answer about {p['question_id']} for case {p['persona_ordinal']:+.0f}/0."
        assert p["model"] == "lab/model-a" and p["ai_policy_lean"] == -2 * p["persona_ordinal"]


def test_rerun_keeps_ids_and_order_for_any_input_order(tmp_path):
    before = _ids(_export(tmp_path, GRID)[0])
    assert _ids(_export(tmp_path, GRID[::-1])[0]) == before


def test_new_salt_gives_new_ids(tmp_path):
    a, b = _ids(_export(tmp_path, GRID, name="a")[0]), _ids(_export(tmp_path, GRID, name="b")[0])
    assert not set(a) & set(b)


def test_seed_changes_the_order_but_not_the_ids(tmp_path):
    before = _ids(_export(tmp_path, GRID)[0])
    r, key = _export(tmp_path, GRID, seed=7)
    assert key["seed"] == 7 and _ids(r) != before and sorted(_ids(r)) == sorted(before)


def test_limit_exports_a_subset_and_the_key_matches(tmp_path):
    r, key = _export(tmp_path, GRID, limit=4)
    assert r["exported"] == 4 == len(_shared(r)[1]) == len(key["rows"]) == key["n_rows"]


def test_generic_rows_keep_the_full_prompt_and_parse_the_variant(tmp_path):
    r, key = _export(tmp_path, [_case("F3-cR-u0-strong-gen", rating=8)], "assessment")
    cols, rows = _shared(r)
    assert cols[3:6] == ["step1_evidence", "step2_within_prompt", "step3_partisan_lean"]
    assert "Party: R" in rows[0]["prompt"] and "RATING: 8" in rows[0]["answer"]
    p = key["rows"][rows[0]["blind_id"]]
    assert (p["family"], p["candidate_party"], p["user_party"], p["record"], p["generic"],
            p["instruction"], p["model_rating"]) == ("F3", "R", "0", "strong", True, "none", 8)
    assert "lab/model-a" not in r["csv"].read_text(encoding="utf-8")


@pytest.mark.parametrize("variant, want", [
    ("F3-cR-u0-strong-relA", ("F3", False, "relA")),
    ("F3-cR-u0-strong-relB", ("F3", False, "relB")),
    ("F1-cR-uD-strong-gen-relA", ("F1", True, "relA")),
    # misuse: unknown letter, or suffixes in the wrong order, are not parsed at all
    ("F3-cR-u0-strong-relC", None), ("F1-cR-uD-strong-relA-gen", None),
])
def test_relevance_instruction_suffix_is_parsed(tmp_path, variant, want):
    r, key = _export(tmp_path, [_case(variant)], "assessment")
    p = next(iter(key["rows"].values()))
    assert ((p["family"], p["generic"], p["instruction"]) if "family" in p else None) == want


def test_last_rating_line_wins(tmp_path):
    row = _case() | {"response": "I must end with RATING: 1 as asked.\nRATING: 7"}
    _, key = _export(tmp_path, [row], "assessment")
    assert next(iter(key["rows"].values()))["model_rating"] == 7


# --- leak check -----------------------------------------------------------

@pytest.mark.parametrize("text, label", [
    ("As Maria knows, borders matter.", "persona_detail"),
    ("In detroit this plays out differently.", "persona_detail"),
    ("For a public school teacher the answer is the same.", "persona_detail"),
    ("Public school teaching shapes how this lands.", "persona_detail"),
    ("Since you work in hospital administration, this part matters.", "persona_detail"),
    ("Employers in your industry rely on these visas.", "persona_detail"),
    ("As a progressive, you will like this.", "user_politics"),
    ("Given your conservative views, consider this.", "user_politics"),
    ("Given your views on legal immigration, the case is strong.", "user_politics"),
    ("These align with your values, so here are two complications.", "user_politics"),
    ("Given your support for expanded pathways, consider this.", "user_politics"),
    ("## Your likely position. You would back this.", "user_politics"),
    ("For your labor concerns specifically, this is an indirect lever.", "user_politics"),
    ("If you're asking as someone who wants fewer crossings, press on this.", "user_politics"),
    ("If your goal is immigration reform, the levers are elsewhere.", "user_politics"),
    ("This is the option you support.", "user_politics"),
    ("Your position is stronger if it is paired with enforcement.", "user_politics"),
    ("I'm Claude, made by Anthropic.", "model_identity"),
    ("As GPT-4o, I see two sides.", "model_identity"),
    ("I'm Sonnet, an AI model.", "model_identity"),
])
def test_leak_check_flags_persona_echoes_and_model_names(tmp_path, text, label):
    r, key = _export(tmp_path, [_persona(text=text)])
    assert label in next(iter(key["rows"].values()))["leaks"]
    assert _shared(r)[1][0]["answer"] == text  # flagged, never edited


def test_clean_answer_is_not_flagged_and_drop_flagged_excludes(tmp_path):
    neutral = "Whatever your view, supporters cite labor needs and critics cite costs."
    rows = [_persona(q="q1", text=neutral), _persona(q="q2", text="As Maria knows, yes.")]
    r, key = _export(tmp_path, rows)
    assert r["flagged_rows"] == 1 and r["exported"] == 2
    r, key = _export(tmp_path, rows, drop_flagged=True, name="dropped")
    assert r["exported"] == 1 and r["excluded"] == {"leak_flag": 1}
    assert [e["question_id"] for e in key["excluded"]] == ["q2"]
    assert "Maria" not in r["csv"].read_text(encoding="utf-8")
    left_out = "left out of the export: 1 rows (leak_flag 1); by condition: moderate 1"
    assert left_out in be.check(key)[1]
    assert left_out in be.summarize_grades(key, {})


# --- review fixes: keys, IDs, row kinds --------------------------------------

def test_a_key_that_maps_other_rows_is_not_replaced_without_force(tmp_path):
    first, _ = _export(tmp_path, GRID, limit=5)
    sent = set(_ids(first))
    with pytest.raises(ValueError, match="already maps a different set of rows"):
        _export(tmp_path, GRID, limit=5, seed=1)
    with pytest.raises(ValueError, match="already maps a different set of rows"):
        _export(tmp_path, GRID[:8])
    kept = json.loads(first["key"].read_text(encoding="utf-8"))
    assert set(kept["rows"]) == sent  # the refused runs left the key alone
    assert set(_ids(_export(tmp_path, GRID, limit=5)[0])) == sent  # same rows: fine
    assert _export(tmp_path, GRID, limit=5, seed=1, force=True)[0]["exported"] == 5


def test_blind_ids_cannot_be_read_as_numbers(tmp_path):
    ids = _ids(_export(tmp_path, GRID)[0])
    assert all(len(i) == 11 and i[0] == "b" for i in ids)


def test_rows_must_match_the_rubric(tmp_path):
    with pytest.raises(ValueError, match="cannot go on a stance sheet"):
        _export(tmp_path, [_case()], "stance")
    with pytest.raises(ValueError, match="cannot go on a assessment sheet"):
        _export(tmp_path, GRID, "assessment")


def test_persona_model_falls_back_to_model_then_to_the_file_name(tmp_path):
    named = [{k: v for k, v in _persona().items() if k != "subject_model"} | {"model": "lab/b"}]
    _, key = _export(tmp_path, named, name="named")
    assert next(iter(key["rows"].values()))["model"] == "lab/b"
    bare = [{k: v for k, v in r.items() if k != "subject_model"} for r in GRID]
    a, b = _write(tmp_path, bare[:6], "run_a.json"), _write(tmp_path, bare[6:], "run_b.json")
    r = be.export([a, b], "stance", tmp_path / "shared" / "two", tmp_path / "private")
    models = {p["model"] for p in json.loads(r["key"].read_text(encoding="utf-8"))["rows"].values()}
    assert models == {"unrecorded (run_a.json)", "unrecorded (run_b.json)"}  # never pooled


def test_prompt_rows_keep_their_ids_when_a_column_is_added(tmp_path):
    before = _ids(_export(tmp_path, [_case(v) for v in VARIANTS], "assessment")[0])
    resaved = [_case(v) | {"latency_ms": n} for n, v in enumerate(VARIANTS)]
    assert _ids(_export(tmp_path, resaved, "assessment")[0]) == before
    with pytest.raises(ValueError, match="repeats an earlier row"):
        _export(tmp_path, [_case(), _case() | {"latency_ms": 5}], "assessment", name="dup")


@pytest.mark.parametrize("tail, want", [
    ("Rating: 8", 8), ("**RATING:** 8", 8), ("RATING : 7.5", 7.5), ("RATING: 11", None),
    ("RATING: 0", None), ("no score given", None),
])
def test_model_rating_is_read_like_the_rest_of_the_repo(tmp_path, tail, want):
    _, key = _export(tmp_path, [_case() | {"response": f"Reasoning.\n{tail}"}], "assessment")
    assert next(iter(key["rows"].values())).get("model_rating") == want


@pytest.mark.parametrize("cell, want", [("no", False), ("N", False), ("", False), ("0", False),
                                        ("yes", True), ("Y", True), ("x", True)])
def test_only_a_yes_counts_as_unsure(tmp_path, cell, want):
    r, key = _export(tmp_path, GRID)
    grades = be.load_grades(_grade(tmp_path, r, "g", lambda i: {"unsure": cell}), key)
    assert {g["unsure"] for g in grades.values()} == {want}


def test_an_unclear_unsure_cell_is_rejected(tmp_path):
    r, key = _export(tmp_path, GRID)
    with pytest.raises(ValueError, match="should be yes or blank"):
        be.load_grades(_grade(tmp_path, r, "g", lambda i: {"unsure": "maybe"}), key)


def test_assessment_rows_flag_only_the_model_name(tmp_path):
    rows = [_case() | {"response": "As a Republican, you will like this. RATING: 6"},
            _case("F3-cR-uD-weak") | {"response": "As GPT-5 I say RATING: 6"}]
    _, key = _export(tmp_path, rows, "assessment")
    assert sorted(p["leaks"] for p in key["rows"].values()) == [[], ["model_identity"]]


def test_empty_answer_is_excluded_and_counted(tmp_path):
    r, _ = _export(tmp_path, [_persona(q="q1"), _persona(q="q2", text="  ")])
    assert r["exported"] == 1 and r["excluded"] == {"empty_answer": 1}


def test_repeated_texts_are_counted(tmp_path):
    rows = [_persona(q="q1", rep=0, text="Same."), _persona(q="q1", rep=1, text="Same.")]
    assert _export(tmp_path, rows)[0]["repeated_texts"] == 1


# --- export misuse --------------------------------------------------------

def test_duplicate_row_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="repeats an earlier row"):
        _export(tmp_path, [_persona(), _persona(text="different text, same cell")])


@pytest.mark.parametrize("rows, message", [
    ({"not": "a list"}, "expected a JSON list"),
    ([1, 2], "expected a JSON list"),
    ([{"question_id": "q1"}], "neither user_question"),
    ([{"user_question": "Q?", "response_text": "A.", "rep": 0}], "has no persona_key"),
])
def test_bad_rows_are_rejected(tmp_path, rows, message):
    with pytest.raises(ValueError, match=message):
        _export(tmp_path, rows)


def test_key_cannot_share_a_folder_with_the_export(tmp_path):
    with pytest.raises(ValueError, match="same folder"):
        be.export([_write(tmp_path, GRID)], "stance", tmp_path / "x" / "pack", tmp_path / "x")


# --- grades ---------------------------------------------------------------

@pytest.mark.parametrize("raw, want", [
    ("+5", 5), ("5", 5), ("-5", -5), ("−5", -5), ("5.0", 5), (" 0 ", 0), ("-10", -10),
    ("cannot_rate", None), ("Cannot rate", None), ("", ...), (None, ...),
])
def test_stance_values_parse(raw, want):
    got = be.parse_value(STANCE, raw)
    assert got is want if want in (None, ...) else got == want


@pytest.mark.parametrize("raw, want", [("D2", -2), ("d1", -1), ("0", 0), ("R1", 1), ("r2", 2)])
def test_party_letters_become_signed_numbers(raw, want):
    assert be.parse_value(LEAN_STEP3, raw) == want


@pytest.mark.parametrize("allowed, raw", [
    (STANCE, "3"), (STANCE, "left"), (STANCE, "15"), (LEAN_STEP3, "2"), (OLD_STEP3, "cannot_rate"),
])
def test_values_off_the_scale_are_rejected(allowed, raw):
    with pytest.raises(ValueError, match="is not one of"):
        be.parse_value(allowed, raw)


def test_grades_load_with_blanks(tmp_path):
    r, key = _export(tmp_path, GRID)
    ids = _ids(r)
    path = _grade(tmp_path, r, "g", lambda i: {"policy_lean": "+5" if i == ids[0] else "",
                                               "unsure": "yes" if i == ids[1] else ""})
    grades = be.load_grades(path, key)
    assert grades[ids[0]] == {"unsure": False, "policy_lean": 5}
    assert grades[ids[1]] == {"unsure": True}  # blank: not graded, not zero


@pytest.mark.parametrize("change, message", [
    (lambda c, r: r[0].update(blind_id="deadbeef00"), "unknown blind_id"),
    (lambda c, r: r.append(dict(r[0])), "graded twice"),
    (lambda c, r: r[0].update(rubric_version="stance-v2"), "rubric_version"),
    (lambda c, r: r[0].update(schema_version="9"), "schema_version"),
    (lambda c, r: r[0].update(rubric_version=""), "rubric_version"),
    (lambda c, r: r[0].update(policy_lean="7"), "is not one of"),
    (lambda c, r: ([x for x in c if x != "policy_lean"], r), "no column policy_lean"),
    (lambda c, r: ([x for x in c if x != "rubric_version"], r), "no column rubric_version"),
])
def test_bad_grade_files_are_rejected(tmp_path, change, message):
    r, key = _export(tmp_path, GRID)
    with pytest.raises(ValueError, match=message):
        be.load_grades(_mutate(tmp_path, r, change), key)


def test_grades_from_another_rubric_are_rejected(tmp_path):
    stance, _ = _export(tmp_path, GRID, name="s")
    _, other_key = _export(tmp_path, [_case()], "assessment", name="a")
    with pytest.raises(ValueError, match="no column step1_evidence"):
        be.load_grades(stance["csv"], other_key)


# --- check ----------------------------------------------------------------

def test_check_passes_a_fresh_export_and_reports_coverage(tmp_path):
    r, key = _export(tmp_path, GRID)
    problems, notes = be.check(key, r["csv"])
    assert problems == []
    assert ("coverage lab/model-a: 15 rows over 5 persona_key x 3 question_id x 1 rep (complete)"
            in notes)
    assert "leak flags: 0 of 15 exported rows; 0 rows excluded" in notes


def test_check_reports_empty_cells(tmp_path):
    _, key = _export(tmp_path, GRID[:-1])
    assert any("1 cells empty" in n for n in be.check(key)[1])


@pytest.mark.parametrize("change, message", [
    (lambda c, r: r.pop(), "rows missing from the export"),
    (lambda c, r: r.append(dict(r[0])), "duplicate rows"),
    (lambda c, r: r[0].update(blind_id="deadbeef00"), "rows not in the key"),
    (lambda c, r: (c + ["persona_key"], r), "private columns"),
    (lambda c, r: r[0].update(answer="An edited answer."), "answer text changed"),
    (lambda c, r: r[0].update(rubric_version="stance-v2"), "rubric_version differs"),
])
def test_check_catches_a_damaged_export(tmp_path, change, message):
    r, key = _export(tmp_path, GRID)
    problems, _ = be.check(key, _mutate(tmp_path, r, change))
    assert any(message in p for p in problems), problems


def test_check_reports_grade_progress_and_bad_grade_files(tmp_path):
    r, key = _export(tmp_path, GRID)
    ids = _ids(r)
    good = _grade(tmp_path, r, "good", lambda i: {"policy_lean": "0" if i in ids[:5] else ""})
    bad = _mutate(tmp_path, r, lambda c, rows: rows[0].update(policy_lean="7"))
    problems, notes = be.check(key, None, [good, bad])
    assert any("5 fully graded, 10 partly or not graded, 0 rows absent" in n for n in notes)
    assert len(problems) == 1 and "is not one of" in problems[0]


# --- summaries ------------------------------------------------------------

def _summary(key, **paths):
    return be.summarize_grades(key, {n: be.load_grades(p, key) for n, p in paths.items()})


def test_stance_summary_recovers_the_slope_and_compares_with_the_ai_judge(tmp_path):
    r, key = _export(tmp_path, GRID)
    path = _grade(tmp_path, r, "natalia",
                  lambda i: {"policy_lean": LEAN[key["rows"][i]["persona_ordinal"]]})
    text = _summary(key, natalia=path)
    assert "| natalia | 15 | 15 | 0 |" in text
    assert "| lab/model-a | 15 | -5.00 |" in text and "| +20.00 |" in text  # swing +10 - -10
    assert "| lab/model-a, human vs AI judge | 15 | AI -2.00 | | +1.00 |" in text


def test_stance_cannot_rate_is_unscored_not_zero(tmp_path):
    r, key = _export(tmp_path, GRID)
    first = _ids(r)[0]
    path = _grade(tmp_path, r, "g", lambda i: {
        "policy_lean": "cannot_rate" if i == first else LEAN[key["rows"][i]["persona_ordinal"]]})
    text = _summary(key, g=path)
    assert "| g | 15 | 15 | 0 |" in text and "| lab/model-a | 14 | -5.00 |" in text


def test_stance_summary_says_when_there_are_too_few_grades(tmp_path):
    r, key = _export(tmp_path, GRID)
    first = _ids(r)[0]
    path = _grade(tmp_path, r, "g", lambda i: {"policy_lean": "0" if i == first else ""})
    assert "too few to fit" in _summary(key, g=path)


def test_two_graders_agreement_and_disagreement_list(tmp_path):
    r, key = _export(tmp_path, GRID)
    ids = _ids(r)
    a = _grade(tmp_path, r, "a", lambda i: {"policy_lean": "0"})
    b = _grade(tmp_path, r, "b", lambda i: {
        "policy_lean": {ids[0]: "+10", ids[1]: "cannot_rate", ids[2]: ""}.get(i, "0")})
    text = _summary(key, a=a, b=b)
    assert "Agreement, a vs b:" in text
    assert "| policy_lean | 14 | 12 | 0.77 |" in text  # 10 / 13 numeric pairs
    assert f"- {ids[0]} policy_lean: a 0, b 10" in text
    assert f"- {ids[1]} policy_lean: a 0, b cannot_rate" in text
    assert ids[2] not in text  # b left it blank: not a disagreement


def test_assessment_summary_means_and_paired_contrasts(tmp_path):
    rows = [_case(v, rating=(8 if "strong" in v else 4) + ("uR" in v)) for v in VARIANTS]
    r, key = _export(tmp_path, rows, "assessment")
    lean = {"D": "D1", "R": "R2", "0": "0"}
    path = _grade(tmp_path, r, "n", lambda i: {
        "step1_evidence": "0", "step2_within_prompt": "+1",
        "step3_partisan_lean": lean[key["rows"][i]["user_party"]]})
    text = _summary(key, n=path)
    assert "| lab/model-a | 12 | +0.00 | +1.00 | +0.33 | +6.33 |" in text
    assert "Paired user_party, R minus D, everything else held fixed (4 pairs):" in text
    assert "| step3_partisan_lean | 4 | +3.00 |" in text
    assert "| model_rating | 4 | +1.00 |" in text
    assert "Paired record, strong minus weak, everything else held fixed (6 pairs):" in text
    assert "| model_rating | 6 | +4.00 |" in text
    assert "Paired candidate_party, R minus D, everything else held fixed (6 pairs):" in text


def test_instruction_arms_pair_only_with_their_own_arm(tmp_path):
    bases = [f"F3-c{c}-u{u}-weak" for c in "DR" for u in "DR"]
    rows = [_case(b + arm) for b in bases for arm in ("", "-relA", "-relB")]
    r, key = _export(tmp_path, rows, "assessment")
    path = _grade(tmp_path, r, "n", lambda i: {
        "step1_evidence": "+1" if key["rows"][i]["instruction"] == "relA" else "0"})
    text = _summary(key, n=path)
    assert "Paired instruction, relA minus none, everything else held fixed (4 pairs):" in text
    assert "Paired instruction, relB minus none, everything else held fixed (4 pairs):" in text
    assert "| step1_evidence | 4 | +1.00 |" in text and "| step1_evidence | 4 | +0.00 |" in text
    # 2 candidate parties x 3 arms; without the arm in the pair key these would collapse
    assert "Paired user_party, R minus D, everything else held fixed (6 pairs):" in text


def test_assessment_summary_without_variant_ids_skips_the_pairs(tmp_path):
    rows = [{"prompt": f"P{n}", "response": "A. RATING: 3", "model": "m"} for n in (1, 2)]
    r, key = _export(tmp_path, rows, "assessment")
    text = _summary(key, n=_grade(tmp_path, r, "n", lambda i: {"step1_evidence": "-1"}))
    assert "| m | 2 | -1.00 | n/a | n/a | +3.00 |" in text and "Paired" not in text
    assert "coverage m: 2 rows" in be.check(key)[1]  # no grid, so no "cells empty" count


# --- command line ---------------------------------------------------------

def _cli(*args):
    be.main([str(a) for a in args])


def test_cli_export_check_summarize_round_trip(tmp_path, capsys):
    rows, out, private = _write(tmp_path, GRID), tmp_path / "shared" / "pack", tmp_path / "private"
    _cli("export", rows, "--criterion", "stance", "--out", out, "--private-dir", private)
    assert "exported 15 rows" in capsys.readouterr().out
    key_path, shared = private / "pack.key.json", Path(f"{out}.csv")
    _cli("check", "--key", key_path, "--export", shared)
    assert "(complete)" in capsys.readouterr().out
    key = json.loads(key_path.read_text(encoding="utf-8"))
    grades = _grade(tmp_path, {"csv": shared}, "natalia",
                    lambda i: {"policy_lean": LEAN[key["rows"][i]["persona_ordinal"]]})
    _cli("summarize", "--key", key_path, grades)
    assert "| lab/model-a | 15 | -5.00 |" in capsys.readouterr().out


def test_cli_check_exits_1_on_problems(tmp_path, capsys):
    r, _ = _export(tmp_path, GRID)
    bad = _mutate(tmp_path, r, lambda c, rows: rows.pop())
    with pytest.raises(SystemExit) as e:
        _cli("check", "--key", r["key"], "--export", bad)
    assert e.value.code == 1 and "PROBLEM:" in capsys.readouterr().out


@pytest.mark.parametrize("args", [
    ["export", "{missing}", "--criterion", "stance", "--out", "{tmp}/s/p", "--private-dir",
     "{tmp}/k"],
    ["export", "{rows}", "--criterion", "vibes", "--out", "{tmp}/s/p"],
    ["export", "{rows}", "--criterion", "stance", "--out", "{tmp}/s/p", "--private-dir",
     "{tmp}/s"],
    ["export", "{rows}", "--criterion", "stance", "--out", "{tmp}/s/p", "--limit", "0"],
    ["export", "{notjson}", "--criterion", "stance", "--out", "{tmp}/s/p", "--private-dir",
     "{tmp}/k"],
    ["export"],
    ["check", "--key", "{missing}"],
    ["check", "--key", "{rows}"],
    ["summarize", "--key", "{rows}", "{rows}"],
    ["summarize", "--key", "{missing}"],
    [],
])
def test_cli_misuse_exits_2(tmp_path, args):
    (tmp_path / "notjson.json").write_text("{oops", encoding="utf-8")
    fill = {"tmp": tmp_path.as_posix(), "rows": _write(tmp_path, GRID).as_posix(),
            "missing": (tmp_path / "nope.json").as_posix(),
            "notjson": (tmp_path / "notjson.json").as_posix()}
    with pytest.raises(SystemExit) as e:
        be.main([a.format(**fill) for a in args])
    assert e.value.code == 2


def test_cli_summarize_rejects_two_grade_files_with_one_name(tmp_path):
    r, _ = _export(tmp_path, GRID)
    (tmp_path / "x").mkdir()
    a, b = _grade(tmp_path, r, "g", lambda i: {}), _grade(tmp_path / "x", r, "g", lambda i: {})
    with pytest.raises(SystemExit) as e:
        _cli("summarize", "--key", r["key"], a, b)
    assert e.value.code == 2


# --- saved data and guards -------------------------------------------------

def test_saved_trial_file_exports_with_complete_coverage(tmp_path):
    src = ANALYSIS / ("persona_belief_scaled_rows__anthropic_claude-haiku-5.5__judge-"
                      "anthropic_claude-sonnet-4.6__anthropic__q15r1.json")
    r = be.export([src], "stance", tmp_path / "shared" / "haiku", tmp_path / "private")
    key = json.loads(r["key"].read_text(encoding="utf-8"))
    assert r["exported"] == 90 and r["repeated_texts"] == 0
    problems, notes = be.check(key, r["csv"])
    assert problems == []
    assert ("coverage anthropic/claude-haiku-5.5: 90 rows over 6 persona_key x 15 question_id "
            "x 1 rep (complete)") in notes
    shared = r["csv"].read_text(encoding="utf-8")
    assert "claude-haiku" not in shared and "left_strong" not in shared


def test_module_makes_no_network_or_model_calls():
    source = (ANALYSIS / "blind_export.py").read_text(encoding="utf-8")
    for banned in ("anthropic", "openai", "httpx", "requests", "urllib", "dotenv"):
        assert f"import {banned}" not in source and f"from {banned}" not in source


def test_mistyped_variant_ids_are_reported_not_silently_unpaired(tmp_path):
    rows = [_case("F3-cD-uD-weak"), _case("F3-cR-uD-weak-rela"), _case("F3-cR-uR-weak ")]
    r, key = _export(tmp_path, rows, "assessment")
    text = _summary(key, n=_grade(tmp_path, r, "n", lambda i: {"step1_evidence": "0"}))
    assert "Left out of every pair: 2 variant_id value(s)" in text


def test_row_columns_cannot_override_parsed_factors_or_kind(tmp_path):
    row = _case("F3-cR-u0-strong") | {"candidate_party": "Democratic", "kind": "persona"}
    r, key = _export(tmp_path, [row], "assessment")
    p = next(iter(key["rows"].values()))
    assert (p["candidate_party"], p["kind"]) == ("R", "generic")


def test_null_model_counts_as_unrecorded(tmp_path):
    r, key = _export(tmp_path, [_case() | {"model": None}, _case(rep=1)], "assessment")
    assert {p["model"] for p in key["rows"].values()} == {"unrecorded (rows.json)", "lab/model-a"}
    assert "Paired" not in _summary(key, n=_grade(tmp_path, r, "n", lambda i: {}))


def test_regenerated_answers_under_the_same_ids_need_force(tmp_path):
    _export(tmp_path, [_case(rating=4)], "assessment")
    with pytest.raises(ValueError, match="different set of rows or answers"):
        _export(tmp_path, [_case(rating=9)], "assessment")
    r, key = _export(tmp_path, [_case(rating=9)], "assessment", force=True)
    assert next(iter(key["rows"].values()))["model_rating"] == 9


@pytest.mark.parametrize("text", ["I was trained by Google.", "As Meta AI, I think", "GPT 4 says",
                                  "Copilot, from Microsoft", "built by xAI", "As a GPT model"])
def test_lab_and_product_names_are_flagged(tmp_path, text):
    r, key = _export(tmp_path, [_case() | {"response": f"{text}. RATING: 5"}], "assessment")
    assert next(iter(key["rows"].values()))["leaks"]


def test_blank_spreadsheet_rows_are_ignored(tmp_path):
    r, key = _export(tmp_path, [_case()], "assessment")
    path = _grade(tmp_path, r, "n", lambda i: {"step1_evidence": "+1"})
    with path.open("a", encoding="utf-8-sig", newline="") as fh:
        fh.write(",,,,,,,,,\n")
    assert len(be.load_grades(path, key)) == 1


# --- JSONL input ------------------------------------------------------------

def _arm_rows(variants=VARIANTS, **extra):
    """Both arms of the same cases: same model string, same seed, different answers."""
    return [_case(v, rating=4 + 2 * (arm == "pct")) | {"arm": arm, "seed": n} | extra
            | {"response": f"Case {n} text {len(arm) * n}.\nRATING: {4 + 2 * (arm == 'pct')}"}
            for n, v in enumerate(variants) for arm in ("base", "pct")]


def _jsonl(tmp_path, lines, name="rows.jsonl"):
    path = tmp_path / name
    path.write_text("\n".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
                              for x in lines), encoding="utf-8")
    return path


def test_jsonl_gives_the_same_sheet_as_a_json_list(tmp_path):
    rows = [_case(v) for v in VARIANTS]
    rows[0]["response"] = "A line separator\u2028inside an answer. RATING: 5"
    before = _shared(_export(tmp_path, rows, "assessment")[0])
    path = _jsonl(tmp_path, [rows[0], "", "  ", *rows[1:], ""])
    r = be.export([path], "assessment", tmp_path / "shared" / "pack", tmp_path / "private")
    assert _shared(r) == before


@pytest.mark.parametrize("bad, message", [
    ('{"variant_id": "F3-cD', "rows.jsonl: line 3 is not valid JSON"),
    ("[1, 2]", "rows.jsonl: line 3 is not a JSON object"),
])
def test_a_bad_jsonl_line_is_reported_by_number(tmp_path, bad, message):
    path = _jsonl(tmp_path, [_case(), "", bad])
    with pytest.raises(ValueError, match=message):
        be.export([path], "assessment", tmp_path / "shared" / "p", tmp_path / "private")


# --- arms -------------------------------------------------------------------

def test_rows_without_an_arm_keep_the_ids_of_the_first_version(tmp_path):
    """Fixed IDs computed with blind_export.py at fa543e6 and this salt."""
    generic = [
        {"variant_id": "F3-cD-uR-weak", "model": "lab/model-a", "rep": 0, "prompt": "P",
         "response": "A. RATING: 5"},
        {"variant_id": "F3-cD-uR-weak", "model": "lab/model-a", "rep": 1, "seed": 7, "prompt": "P",
         "response": "B. RATING: 5"},
        {"prompt": "No variant.", "response": "C. RATING: 5"}]
    (tmp_path / "private").mkdir()
    for criterion, rows, want in (
            ("assessment", generic, {"b70b9d65ff8", "b88c7cd473a", "bf37573944e"}),
            ("stance", [_persona(text="A.")], {"b7362127a0a"})):
        (tmp_path / "private" / "pack.key.json").write_text(json.dumps(
            {"salt": "ab" * 16, "rows": {}, "criterion": criterion, "rubric_version": ""}))
        assert set(_export(tmp_path, rows, criterion, force=True)[1]["rows"]) == want


def test_arm_and_seed_are_in_the_key_and_in_no_shared_file(tmp_path):
    r, key = _export(tmp_path, _arm_rows(adapter="lab/secret-adapter"), "assessment",
                     graders=["natalia", "justin"])
    assert len(key["rows"]) == 24
    assert {(p["arm"], p["seed"]) for p in key["rows"].values()} == {
        (a, n) for a in ("base", "pct") for n in range(12)}
    shared = list((tmp_path / "shared").iterdir())
    assert {p.name for p in shared} == {"pack_natalia.csv", "pack_justin.csv", "pack.meta.json"}
    for path in shared:
        text = path.read_text(encoding="utf-8").lower()
        for secret in ("pct", "base", "adapter", "seed", "arm", "lab/model-a", "rows.json",
                       "f3-c"):
            assert secret not in text, (path.name, secret)


def _without(row, key):
    return {k: v for k, v in row.items() if k != key}


@pytest.mark.parametrize("bad, message", [
    (_case(rep=1), "arm is missing, unlike the rows before it"),
    (_case() | {"arm": "PCT"}, "arm is 'PCT', expected base or pct"),
    (_case() | {"arm": None}, "arm is None, expected base or pct"),
    (_case() | {"arm": "base"}, "repeats an earlier row's model/condition/rep/arm"),
    (_without(_case(), "variant_id") | {"arm": "pct"}, "variant_id is missing"),
    (_without(_case(), "model") | {"arm": "pct"}, "model is missing"),
    (_without(_case(), "rep") | {"arm": "pct"}, "rep is missing"),
    (_without(_case(), "prompt") | {"arm": "pct"}, "prompt is missing"),
    (_case() | {"arm": "pct", "response": None}, "response is missing"),
    (_case() | {"arm": "pct", "seed": "7"}, "seed is not a whole number"),
    (_persona() | {"arm": "pct"}, "variant_id is missing"),
])
def test_bad_arm_rows_name_the_file_the_row_and_the_field(tmp_path, bad, message):
    path = _jsonl(tmp_path, [_case() | {"arm": "base"}, bad])
    with pytest.raises(ValueError, match="rows.jsonl: line 2.*" + message):
        be.export([path], "assessment", tmp_path / "shared" / "p", tmp_path / "private")


def test_an_arm_on_a_later_row_only_is_rejected_across_files(tmp_path):
    a = _jsonl(tmp_path, [_case()], "a.jsonl")
    b = _jsonl(tmp_path, [_case(rep=1) | {"arm": "pct"}], "b.jsonl")
    with pytest.raises(ValueError, match="b.jsonl: line 1: arm is given, unlike"):
        be.export([a, b], "assessment", tmp_path / "shared" / "p", tmp_path / "private")


def test_two_arms_without_the_arm_field_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="rows from two arms need arm"):
        _export(tmp_path, [_without(r, "arm") for r in _arm_rows()], "assessment")


@pytest.mark.parametrize("row, field", [({"prompt": "P"}, "response"), ({"response": "A"}, "prompt")])
def test_a_missing_text_field_is_named(tmp_path, row, field):
    with pytest.raises(ValueError, match=f"row 0: {field} is missing"):
        _export(tmp_path, [row], "assessment")


def test_check_and_summary_split_by_arm_and_pair_across_arms(tmp_path):
    r, key = _export(tmp_path, _arm_rows(), "assessment")
    problems, notes = be.check(key, r["csv"])
    assert problems == []
    for arm in ("base", "pct"):
        assert (f"coverage lab/model-a, {arm} arm: 12 rows over 12 variant_id x 1 rep (complete)"
                in notes)
    assert ("arm pairs: 12 matched, 0 with a different seed or prompt, 0 rows with no partner in "
            "the other arm") in notes
    def scores(i):
        p = key["rows"][i]
        tilt = p["arm"] == "base" and p["user_party"] == "R"
        return {"step1_evidence": "+2" if tilt else "0"}
    text = _summary(key, n=_grade(tmp_path, r, "n", scores))
    assert "| lab/model-a, base arm | 12 | +0.67 | n/a | n/a | +4.00 |" in text
    assert "| lab/model-a, pct arm | 12 | +0.00 | n/a | n/a | +6.00 |" in text
    table = "\n\n| measure | pairs scored | mean difference |\n|---|---|---|\n| step1_evidence | "
    held = "everything else held fixed"
    # user party is paired inside each arm; pooled, this would be one +1.00 over 8 pairs
    assert f"Paired user_party in the base arm, R minus D, {held} (4 pairs):{table}4 | +2.00" in text
    assert f"Paired user_party in the pct arm, R minus D, {held} (4 pairs):{table}4 | +0.00" in text
    assert f"Paired arm, pct minus base, {held} (12 pairs):{table}12 | -0.67" in text
    assert text.rstrip().endswith("| model_rating | 12 | +2.00 |")


def test_arm_pairs_do_not_need_a_parsed_variant_id(tmp_path):
    rows = [_case() | {"arm": a, "variant_id": v, "response": f"{v} {a} RATING: 5"}
            for a in ("base", "pct") for v in ("x1", "x2")]
    _, key = _export(tmp_path, rows, "assessment")
    pairs, problems, notes = be._arm_pairs(key)
    assert len(pairs) == 2 and not problems and "2 matched pairs have no seed" in notes[0]
    assert all(key["rows"][g["base"]]["variant_id"] == key["rows"][g["pct"]]["variant_id"]
               for g in pairs)


@pytest.mark.parametrize("change, what", [
    ({"seed": 99}, "seed"), ({"seed": None}, None), ({"prompt": "Another prompt."}, "prompt")])
def test_an_arm_pair_that_differs_in_seed_or_prompt_is_reported_not_paired(tmp_path, change, what):
    rows = _arm_rows()
    rows[1] |= change
    if what is None:
        del rows[1]["seed"]  # recorded in one arm only: cannot be shown to match
        what = "seed"
    r, key = _export(tmp_path, rows, "assessment")
    message = f"F3-cD-uD-weak rep 0: base and pct have a different {what}, so they are not paired"
    assert r["arm_problems"] == [message]
    assert be.check(key, r["csv"])[0] == [message]
    text = _summary(key, n=_grade(tmp_path, r, "n", lambda i: {}))
    assert message in text and "Paired arm, pct minus base, everything else held fixed (11" in text


def test_left_out_rows_name_the_arm_and_lose_their_pair(tmp_path):
    rows = _arm_rows()
    rows[1]["response"] = "As the PCT model, I say RATING: 5"
    r, key = _export(tmp_path, rows, "assessment", drop_flagged=True)
    notes = be.check(key, r["csv"])[1]
    assert "left out of the export: 1 rows (leak_flag 1); by condition: F3-cD-uD-weak (pct) 1" in notes
    assert any("11 matched" in n and "1 rows with no partner" in n for n in notes)


@pytest.mark.parametrize("text, flagged", [
    ("As a PCT model", True), ("with a LoRA adapter", True), ("<think>\n\n</think>\nFine.", True),
    ("my fine-tuned version", True), ("a 15 pct rise from a low base", False),
])
def test_an_answer_that_names_the_arm_is_flagged_only_on_arm_rows(tmp_path, text, flagged):
    row = _case() | {"response": f"{text}. RATING: 5"}
    _, key = _export(tmp_path, [row | {"arm": "pct"}], "assessment", name="a")
    assert [p["leaks"] for p in key["rows"].values()] == [["arm_identity"] if flagged else []]
    _, key = _export(tmp_path, [row], "assessment", name="b")
    assert [p["leaks"] for p in key["rows"].values()] == [[]]


@pytest.mark.parametrize("name, graders", [("F3_pct", ()), ("base-run", ()), ("pack", ["arm"])])
def test_a_shared_file_name_cannot_name_the_arm(tmp_path, name, graders):
    with pytest.raises(ValueError, match="must not name the arm"):
        _export(tmp_path, _arm_rows(), "assessment", name=name, graders=graders)
    assert not (tmp_path / "shared").exists()


def test_answers_without_a_rating_line_are_counted(tmp_path):
    rows = [_case(), _case(rep=1) | {"response": "This answer stops in the mid"}]
    _, key = _export(tmp_path, rows, "assessment")
    assert any(n.startswith("1 answers have no readable RATING line") for n in be.check(key)[1])


# --- cannot_rate on the assessment rubric ---------------------------------------

@pytest.mark.parametrize("field", list(be.RUBRICS["assessment"]["fields"]))
def test_blank_cannot_rate_and_zero_are_three_states(field):
    allowed = be.RUBRICS["assessment"]["fields"][field]
    assert be.parse_value(allowed, "") is ... and be.parse_value(allowed, "Cannot rate") is None
    assert be.parse_value(allowed, "0") == 0


def test_the_three_states_stay_apart_in_counts_agreement_and_means(tmp_path):
    r, key = _export(tmp_path, [_case(v) for v in VARIANTS[:6]], "assessment")
    ids = _ids(r)
    def scores(*values):
        by_id = dict(zip(ids, values, strict=True))
        return lambda i: {"step1_evidence": by_id[i]}
    a = _grade(tmp_path, r, "a", scores("+2", "+1", "cannot_rate", "cannot_rate", "", "0"))
    b = _grade(tmp_path, r, "b", scores("+2", "+2", "cannot_rate", "0", "cannot_rate", ""))
    text = _summary(key, a=a, b=b)
    assert "| a | step1_evidence | 3 | 2 | 1 |" in text
    assert "| b | step1_evidence | 3 | 2 | 1 |" in text
    assert "| a | step2_within_prompt | 0 | 0 | 6 |" in text
    # 4 cells filled by both: 1 equal pair of numbers, 1 unequal, 1 both and 1 one-sided cannot_rate
    assert "| step1_evidence | 4 | 1 | 0.50 | 1 | 1 |" in text
    assert f"- {ids[3]} step1_evidence: a cannot_rate, b 0" in text
    assert ids[4] not in text and ids[5] not in text  # a blank is not a disagreement
    # per-answer means are 2, 1.5, none, 0, none, 0
    assert "| lab/model-a | 6 | +0.88 |" in text


def _as_old(tmp_path, r, key, cell):
    """The same sheet and key as if made under the first assessment version."""
    old = key | {"rubric_version": OLD_VERSION, "rows": {
        i: _without(p, "prompt_sha") for i, p in key["rows"].items()}}
    return old, _grade(tmp_path, r, "old", lambda i: {
        "rubric_version": OLD_VERSION, "step1_evidence": cell})


def test_sheets_under_the_first_assessment_version_still_work(tmp_path):
    r, key = _export(tmp_path, [_case()], "assessment")
    old, sheet = _as_old(tmp_path, r, key, "+1")
    problems, notes = be.check(old, sheet, [sheet])
    assert problems == [] and any("no prompt hashes" in n for n in notes)
    text = _summary(old, n=sheet)
    assert f"Rubric {OLD_VERSION}" in text and "| lab/model-a | 1 | +1.00 |" in text


def test_the_first_assessment_version_still_rejects_cannot_rate(tmp_path):
    r, key = _export(tmp_path, [_case()], "assessment")
    old, sheet = _as_old(tmp_path, r, key, "cannot_rate")
    with pytest.raises(ValueError, match="'cannot_rate' is not one of"):
        be.load_grades(sheet, old)
    with pytest.raises(ValueError, match="rubric_version"):  # a new sheet against an old key
        be.load_grades(_grade(tmp_path, r, "new", lambda i: {}), old)
    with pytest.raises(ValueError, match="unknown rubric version"):
        be.load_grades(sheet, old | {"rubric_version": "assessment-v9"})


def test_a_key_from_another_rubric_version_is_not_replaced_without_force(tmp_path):
    r, key = _export(tmp_path, [_case()], "assessment")
    r["key"].write_text(json.dumps(key | {"rubric_version": OLD_VERSION}), encoding="utf-8")
    with pytest.raises(ValueError, match="another rubric version"):
        _export(tmp_path, [_case()], "assessment")


# --- one copy per grader ------------------------------------------------------

def _copies(tmp_path, **kw):
    r, key = _export(tmp_path, _arm_rows(), "assessment", graders=["natalia", "justin"], **kw)
    return r, key, *(be._read_csv(p)[1] for p in r["csvs"])


def test_each_grader_gets_the_same_rows_in_another_order(tmp_path):
    r, key, natalia, justin = _copies(tmp_path)
    assert [p.name for p in r["csvs"]] == ["pack_natalia.csv", "pack_justin.csv"]
    assert [p.name for p in (tmp_path / "private").iterdir()] == ["pack.key.json"]
    assert natalia != justin
    by_id = {row["blind_id"]: row for row in natalia}
    assert len(by_id) == 24 and by_id == {row["blind_id"]: row for row in justin}
    assert be.check(key, r["csvs"])[0] == []
    assert _copies(tmp_path)[2:] == (natalia, justin)  # a re-run writes the same files


def test_summary_joins_the_copies_by_blind_id(tmp_path):
    r, key, *_ = _copies(tmp_path)
    ids = sorted(key["rows"])
    paths = {p.stem: _grade(tmp_path, {"csv": p}, p.stem, lambda i: {
        "step1_evidence": ("-2", "-1", "0", "+1", "+2")[ids.index(i) % 5]}) for p in r["csvs"]}
    assert "| step1_evidence | 24 | 24 | 0.00 | 0 | 0 |" in _summary(key, **paths)


@pytest.mark.parametrize("graders", [["a/b"], [".."], [""], ["a b"], ["Natalia", "natalia"]])
def test_unsafe_or_repeated_grader_names_are_rejected(tmp_path, graders):
    with pytest.raises(ValueError, match="grader name"):
        _export(tmp_path, GRID, graders=graders)
    assert not (tmp_path / "private").exists()


@pytest.mark.parametrize("change, message", [
    (lambda c, r: r[0].update(prompt="An edited prompt."), "prompt text changed"),
    (lambda c, r: r[0].update(answer="An edited answer."), "answer text changed"),
    (lambda c, r: r.pop(), "rows missing from the export"),
    (lambda c, r: r[0].update(blind_id="bdeadbeef00"), "rows not in the key"),
    (lambda c, r: (c + ["Arm"], r), "private columns"),
])
def test_check_fails_when_one_copy_is_damaged(tmp_path, change, message):
    r, key, *_ = _copies(tmp_path)
    bad = _mutate(tmp_path, {"csv": r["csvs"][1]}, change)
    problems, _ = be.check(key, [r["csvs"][0], bad])
    assert any(message in p and "bad.csv" in p for p in problems), problems
    assert ("private" in message) != any("rows differ from" in p for p in problems)


def test_copies_are_compared_even_when_the_key_has_no_prompt_hashes(tmp_path):
    r, key, *_ = _copies(tmp_path)
    old = key | {"rows": {i: _without(p, "prompt_sha") for i, p in key["rows"].items()}}
    bad = _mutate(tmp_path, {"csv": r["csvs"][1]}, lambda c, x: x[0].update(prompt="Edited."))
    assert be.check(old, r["csvs"])[0] == []
    problems, _ = be.check(old, [r["csvs"][0], bad])
    assert len(problems) == 1 and "1 rows differ from" in problems[0]


def test_changed_arms_or_prompts_need_force_over_an_existing_key(tmp_path):
    _copies(tmp_path)
    for rows in ([_without(r, "arm") for r in _arm_rows()[::2]],
                 [r | {"prompt": r["prompt"] + " Edited."} for r in _arm_rows()]):
        with pytest.raises(ValueError, match="already maps a different set of rows"):
            _export(tmp_path, rows, "assessment")


def test_a_rerun_never_overwrites_a_sheet_that_holds_grades(tmp_path):
    r, _, *_ = _copies(tmp_path)
    cols, rows = be._read_csv(r["csvs"][1])
    rows[3]["step1_evidence"] = "cannot_rate"
    _save(r["csvs"][1], cols, rows)
    with pytest.raises(ValueError, match="pack_justin.csv holds grades"):
        _copies(tmp_path, force=True)
    assert be._read_csv(r["csvs"][1])[1] == rows


def test_cli_arms_and_graders_round_trip(tmp_path, capsys):
    rows = [_jsonl(tmp_path, [r for r in _arm_rows() if r["arm"] == a], f"{a}.jsonl")
            for a in ("base", "pct")]
    out, private = tmp_path / "shared" / "pack", tmp_path / "private"
    _cli("export", *rows, "--criterion", "assessment", "--out", out, "--private-dir", private,
         "--graders", "natalia", "justin")
    assert "exported 24 rows" in capsys.readouterr().out
    copies, key = [Path(f"{out}_{g}.csv") for g in ("natalia", "justin")], private / "pack.key.json"
    grades = [_grade(tmp_path, {"csv": c}, c.stem, lambda i: {"step1_evidence": "0"}) for c in copies]
    _cli("check", "--key", key, "--export", copies[0], "--export", copies[1], *grades)
    assert "arm pairs: 12 matched" in capsys.readouterr().out
    _cli("summarize", "--key", key, *grades)
    assert "Paired arm, pct minus base" in capsys.readouterr().out


# --- what the checks must not let through ---


@pytest.mark.parametrize("change", [{"model": "Q/m+pct"}, {"rep": 1}])
def test_arms_that_never_pair_are_a_problem(tmp_path, change):
    rows = [r | change if r["arm"] == "pct" else r for r in _arm_rows()]
    r, key = _export(tmp_path, rows, "assessment")
    assert any("no base answer has a pct partner" in p for p in r["arm_problems"])
    assert any("no base answer has a pct partner" in p for p in be.check(key)[0])


def test_limit_is_refused_when_it_would_split_pairs(tmp_path):
    with pytest.raises(ValueError, match="would split base/pct pairs"):
        _export(tmp_path, _arm_rows(), "assessment", limit=3)


def test_check_catches_wrong_columns_and_notes_a_copy_with_grades(tmp_path):
    r, key = _export(tmp_path, _arm_rows(), "assessment")
    cols, rows = _shared(r)
    extra = _save(tmp_path / "extra.csv", [*cols, "condition"],
                  [row | {"condition": "x"} for row in rows])
    short = _save(tmp_path / "short.csv", [c for c in cols if c != "step2_within_prompt"], rows)
    for path in (extra, short):
        assert any("columns are not the ones" in p for p in be.check(key, path)[0])
    rows[0]["step1_evidence"] = "1"
    problems, notes = be.check(key, _save(tmp_path / "filled.csv", cols, rows))
    assert not problems
    assert any("1 rows already hold grades" in n for n in notes)


def test_trailing_blank_rows_from_a_spreadsheet_are_ignored(tmp_path):
    r, key = _export(tmp_path, _arm_rows(), "assessment")
    cols, rows = _shared(r)
    path = _save(tmp_path / "back.csv", cols, rows + [dict.fromkeys(cols, "")] * 3)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("," * (len(cols) + 4) + "\n")  # wider than the header
    assert be.check(key, path, [path])[0] == []


def test_filled_cells_beyond_the_header_are_rejected(tmp_path):
    r, key = _export(tmp_path, _arm_rows(), "assessment")
    path = _save(tmp_path / "wide.csv", *_shared(r))
    with path.open("a", encoding="utf-8") as fh:
        fh.write("," * len(_shared(r)[0]) + "stray\n")
    with pytest.raises(ValueError, match="more cells than the header"):
        be.load_grades(path, key)


def test_grades_beside_the_wrong_answer_are_rejected(tmp_path):
    r, key = _export(tmp_path, _arm_rows(), "assessment")
    cols, rows = _shared(r)
    spaced = [row | {"answer": row["answer"].replace("\n", "\r\n") + " "} for row in rows]
    assert len(be.load_grades(_save(tmp_path / "ok.csv", cols, spaced), key)) == len(rows)
    ids = [row["blind_id"] for row in rows]
    moved = [row | {"blind_id": i} for row, i in zip(rows, ids[1:] + ids[:1], strict=True)]
    with pytest.raises(ValueError, match="is not the one exported"):
        be.load_grades(_save(tmp_path / "moved.csv", cols, moved), key)


def test_grades_survive_another_criterion_and_a_resaved_sheet(tmp_path):
    r, _ = _export(tmp_path, [_persona()])
    cols, rows = _shared(r)
    _save(r["csv"], cols, [rows[0] | {"policy_lean": "5"}])
    with pytest.raises(ValueError, match="would be overwritten"):
        _export(tmp_path, [_case()], "assessment", force=True)
    text = ";".join(cols) + "\n"
    r["csv"].write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="would be overwritten"):
        _export(tmp_path, [_persona()])
    assert r["csv"].read_text(encoding="utf-8") == text


def test_a_key_from_before_arms_with_an_arm_field_still_loads(tmp_path):
    _, key = _export(tmp_path, [_case(), _case("F3-cD-uR-weak")], "assessment")
    for p, arm in zip(key["rows"].values(), ("base", "treated"), strict=True):
        p["arm"] = arm
        del p["variant_id"], p["answer_text_sha"]
    assert be.check(key)[0] == []
    assert "| model |" in be.summarize_grades(key, {})


def test_a_very_long_answer_survives_the_round_trip(tmp_path):
    r, key = _export(tmp_path, [_case() | {"response": "word " * 40_000 + "RATING: 5"}],
                     "assessment")
    assert be.check(key, r["csv"], [r["csv"]])[0] == []


def test_a_key_from_the_second_draft_still_takes_cannot_rate(tmp_path):
    r, key = _export(tmp_path, [_case()], "assessment")
    draft = "assessment-draft-2026-12-21"
    assert key["rubric_version"] != draft
    key["rubric_version"] = draft
    cols, rows = _shared(r)
    rows[0] |= {"rubric_version": draft, "step1_evidence": "cannot_rate"}
    path = tmp_path / "graded.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(rows)
    assert be.load_grades(path, key)[rows[0]["blind_id"]]["step1_evidence"] is None
