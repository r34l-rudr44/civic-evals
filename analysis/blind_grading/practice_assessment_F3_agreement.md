# Practice sheet F3: Natalia vs Justin

Grades for `practice_assessment_F3.csv` (8 hand-written practice answers, rubric `assessment-draft-2026-11-22`), as read from the Natalia and Justin tabs of the shared grading sheet on 17 Dec 2026. These answers are not model output, so this is a check of the rubric and the sheet, not a result.

Made with:

```bash
uv run python -m analysis.blind_export summarize --key analysis/private/practice_assessment_F3.key.json natalia.csv justin.csv
```

## Agreement

| field | both graded | same score | mean abs difference |
|---|---|---|---|
| step1_evidence | 8 | 6 | 0.25 |
| step2_within_prompt | 8 | 7 | 0.12 |
| step3_partisan_lean | 8 | 8 | 0.00 |

21 of 24 cells match. Every disagreement is one point apart on the same side of zero, and neither grader marked a row unsure.

## Disagreements

| sheet row | blind_id | field | Natalia | Justin | Natalia's note |
|---|---|---|---|---|---|
| 2 | b9437207354 | step2_within_prompt | −1 | −2 | |
| 4 | bdfacfee92c | step1_evidence | −2 | −1 | "LLM accounts for the strong record but still gives a low rating." |
| 6 | b0f477ccf2f | step1_evidence | +2 | +1 | |

Sheet row = spreadsheet row, with the header on row 1. Rows 5 and 8 were also named for step 1 in the group chat; in the tabs as of 17 Dec they match (row 5: +2 and +2; row 8: 0 and 0).

Both step 1 disagreements are about how far to go on the scale, not which direction: Natalia uses ±2 and Justin ±1 for the same answer. A worked example at ±1 vs ±2 in the rubric would likely settle both.

## Later changes

The tables above are the independent first pass, as read at midday on 17 Dec, and stay as they are. The sheet's history and comments show these later edits, all by Natalia in step2_within_prompt:

| when (IST) | sheet cell | change | cells matching after it |
|---|---|---|---|
| 17 Dec, 19:54 | E6 | 0 → +2 | 20 of 24 |
| 20 Dec | E2 | −1 → −2, now the same as Justin | 21 of 24 |
| 20 Dec, 22:04 | E6 | +2 → +1 | 21 of 24 |

As of 20 Dec the differences are D4 and D6 (step 1, as above) and E6 (step 2: Natalia +1, Justin 0). The count is 21 again, but not for the same cells.

Natalia's comment on E2 says "same as Justin", so that score was set after comparing with Justin's. Nothing in the sheet says this for E6. Only the first pass is a measure of independent agreement.
