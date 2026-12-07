---
"piros-spellbook": patch
---

`implement-spec`: with one review model and `fix_command` set, the review was saved as `review.md`, which is also the fixer's `{review}` output, so the fixer got its own output file as its only input and overwrote the review. In a real opencode run the fixer then ran a full review of its own through the `code-review` skill, at five times the review's cost. A single review now goes to `review-1.md` whenever a fix round follows. The fix round is also skipped when every successful review says only `None`, and the `opencode` preset's fix prompt tells the fixer not to run a review of its own. Covered by 3 new checks.
