# Apply and re-review

Read this when the user says "apply" or names numbers after a report in Apply mode. Section numbers point to SKILL.md.

"apply" means every numbered item still on the list, a pre-existing one included only when its line says `Recommended: apply here.`; "apply 1-4" or "all except 3" means those. A pre-existing item marked `file it`, and any left-out item, is acted on only when named, as in "apply 2, 6, L1". "file 5" means open an issue for a pre-existing item: hand it, as reported, to whatever files issues in this session. This skill doesn't file.

Questions are acted on only when answered. "2a" applies the code fix like any item. "2b" edits the source instead when it's a file in the repo; for an issue or PR description, print the new text and change it only after a yes. A bare "apply" or a named number skips an unanswered question; list it as `Unanswered: 2.` in the report, and ask it again once the round is done (below). A design-choice question has no sides: the user's answer is the reason; offer to add it to the PR description (a code comment when there is no PR), and add it after a yes.

- When §1 pinned a PR or branch base, re-resolve it now: re-run `pr.py state` for a PR, or re-fetch the base ref for a branch. If the base or head moved since the pin (a rebase, a force-push, new commits landed upstream), say so and ask whether to re-run §1-5 against the new diff before continuing. The pre-apply/post-apply diff below only catches regressions from the fix itself; it can't be assumed to still be reviewing what the original report was about.
- Before editing, take a snapshot as in §1. Call it the pre-apply snapshot.
- Apply only what was picked. Fix what your own change broke; anything else you find goes through §4 unfixed, then into this round's report: a new number either way, decorated `(pre-existing)` if this change didn't cause it.
- Keep each change minimal. A bug fix gets a test that fails without it, when the repo has tests; for a fix that scopes or filters data per key, that test needs two keys whose correct values differ, not one shared fixture both paths would satisfy. If §4 reproduced the bug with a new test, bring that test over.
- Run the repo's own checks afterward. Find them in agent docs first, then in the scripts of `package.json`, `Makefile`, `justfile`, or the equivalent.
- Snapshot again; the post-apply snapshot is the revision for this round. Re-review only `git diff <pre-apply> <post-apply>`, with the same briefs from [reviewer-common.md](reviewer-common.md) and its role files, and the §4 verification, and report by number. New findings take the §5 shape and continue the numbering.

```text
Applied 1-3. Not applied: 4.
Closed: 1, 2. Added a test for 1.
Still open: 3. Scroll is restored, but only after the first paint, so the view jumps.

Ran `pnpm check` and `pnpm test`: both pass.
```

Then say what you didn't run, and ask each unanswered question again with the question tool, one at a time: the question's title, then its two sides as the choices with the recommended one first, or free text for a design-choice question. The user said to apply first, not to drop the question, and shouldn't have to scroll back or type "ask me 2 again". Act on an answer as above, in a new round. With none unanswered, stop again. On "apply until clean", keep applying new findings and re-reviewing without stopping, three rounds at most, then report what is left and re-ask then, not between rounds. Never answer a question for the user: a new one ends the loop, and the report lists it.

Never commit, push, switch branches, or open a PR. Don't file an issue from this skill: on "file 5", hand it off as above.
