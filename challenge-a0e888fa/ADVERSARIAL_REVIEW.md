# Adversarial review: challenge-a0e888fa

Official statement used: the 2026-12-14 BUCT period-2 cleaning page, including organizer revision 2. Cases are published aggregate-table transcriptions with storage or encoding faults, a dictionary, per-metric unit and QC rules, and a cleaning workorder. Do not infer population statistics or impute missing or invalid source values. There is no runtime `quality-gold.md`.

## What was weak

The previous script already refused imputation, but it still failed several checks against that statement:

- It copied a workorder into the report and did not execute it. A line that said to keep conflicts, or not to cap values, did not change behavior.
- It assumed a long table with `metric` and `unit` columns. A wide aggregate table whose units live on the field could not be converted.
- QC limits on an analyte were applied to every numeric column, including sample size.
- Below-detection tokens such as `<0.05`, Chinese `未检出`, and thousands separators were easy to blank or misread.
- Conflicting rows with the same key were dropped, so the disagreement disappeared.
- `1,250` was treated as an ambiguous decimal because that pattern was tested before the thousands pattern.
- Rewriting the unit label happened before the unit column was visited, so the canonical unit was overwritten by the original label.
- A prohibition such as “不盖帽” was classified as a request to cap, because the word 盖帽 was present.

## What was kept

The stronger script still does not impute, does not compute a mean or standard deviation, does not overwrite `/input`, and still writes `result.json` before the heavy work. Exact duplicates can be dropped. Out-of-range values stay unless the workorder says to exclude them, in which case they are listed in their own file. Unit conversion happens only with a dictionary factor. The quality report is rebuilt by rereading the output files.

## Local checks

Synthetic fixtures only. The long-table fixture kept ND, `<0.05`, `-999`, and `abc`; converted `12.5 ug/L` to `0.0125 mg/L` without scaling `n`; flagged `250` and kept it; kept two conflicting rows; dropped one exact duplicate; refused a mean-imputation line; and passed the consistency flags. Wide-table, GB18030, UTF-16, semicolon, headerless, SQLite, and empty-input fixtures also ran. Empty input produced `status=error` and exit code 0. Input hashes were unchanged.

## Limits

Official cases were not run. An unrecognized workorder sentence is recorded and does not change cells; if that sentence was a real instruction the script does not understand, the run is `partial`. Decimal commas such as `1,25` are left unchanged rather than guessed. Date order is not guessed when both day and month are possible.
