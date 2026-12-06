---
"piros-spellbook": patch
---

`implement-spec`: `spec run` can run one review per model (`review_models`, for example two model families that check each other) and then a single fix round (`fix_command`, with `fix_model`). The fixer reads the reviews, writes a consolidated `review.md`, and commits the findings its prompt selects (typically only those every review reports). The runner removes anything it left uncommitted and rolls the integration branch back when the fixer fails, hits its turn cap or wall time, or when the new `test_command` fails afterwards. The round never repeats, and a discarded fix does not change the exit code. `spec review` also honours `review_models`. Covered by 11 new checks.
