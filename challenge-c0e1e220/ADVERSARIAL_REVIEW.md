# Adversarial review: challenge-c0e1e220

Official statement used: the 2026-12-14 BUCT period-2 statistics page. The repaired cases are attributed UCI Concrete (1030), Iris (150, bezdek variant), and Wine (178), plus SQLite databases. The script must not assume those files are tiny grouped CSVs, and it must not ship precomputed answers.

## What was weak

- One numeric column was chosen by “most numbers,” and a group column was accepted only when it was mostly non-numeric. Wine’s integer `Class` was skipped. Concrete, which has no group, could be analyzed as a single arbitrary column.
- `task.md` was not read, so a named outcome or an instruction not to invent a t test had no effect.
- SQLite used the first table in alphabetical order, which can be a dictionary.
- Headerless files with a class label in the first row were treated as if that row were the header.
- The primary analysis always dropped 1.5×IQR points. On a clean measurement that is a real high value, that changes the mean. The other set of numbers was easy to miss.
- Effect-size names did not distinguish ε² = H/(n−1) from (H−k+1)/(n−k). Pairwise p-values were not multiplicity-adjusted.
- Shapiro on a large sample could force a rank test even when the task was a mean comparison.

## What was kept

Missing values are still excluded and never set to 0. Duplicate rows are still counted. Welch, Mann–Whitney, ANOVA, Kruskal–Wallis, Cohen’s d, eta-squared, and t confidence intervals are still computed from the rows. Both the parametric and rank tests are now saved. The primary set includes flagged outliers unless the task says to exclude them; the other set is always present. No group column means no t test. `analysis_code.py` recomputes means from the cleaned file.

## Local checks

Synthetic fixtures only. A species table kept a planted extreme value in the primary mean and reported a lower sensitivity mean; the confidence interval contained the primary mean; `analysis_code.py` matched. A numeric `Class` column was used as the group, and one NA was not counted. An all-numeric strength table stayed `descriptive_only` and produced a regression R². SQLite selected `measurements` rather than `dictionary`. A headerless file used column names from `task.md`. `outlier_policy=exclude` reversed which set was primary. Empty input returned `status=error` and exit code 0.

## Limits

Official UCI files and official SQLite databases were not run. Tests across many outcomes are not family-wise corrected. The Hodges–Lehmann median difference has no confidence interval. Paired analysis runs only when the task says the design is paired. The no-SciPy path uses the incomplete-beta tail and, with ties, a normal approximation for Mann–Whitney; with SciPy, SciPy’s p-value is reported when the two agree.
