# Preflight

Read this from SKILL.md §1 when the revision is a PR, after `scripts/pr.py state` has run.

First match wins:

1. **Re-review**: `last_reviewed_sha` is set, `reviewed_at_head` is false, and the PR is open and not a draft. Don't ask; run the Re-review below. The user's words override ("full review" runs a full one).
2. **Ask**: any of these hold:
   - The PR is closed or merged.
   - The PR is a draft, and the user didn't say to review it anyway. Asking for a review, or invoking this skill, doesn't count.
   - `reviewed_at_head` is true.
   - `threads.open` is above zero.
3. Otherwise, no question: review as usual.

On Ask, have the user pick one, and say what triggered it:

- **Skip**: print the Context-only report below. Nothing else runs.
- **Novel only**: review, and pass the thread anchors to the reviewers so findings already raised drop out. The report takes the Supplemental shape below. Leave this choice out when `reviewed_at_head` triggered: nothing has changed since the last review.
- **Full review**: review as if there were no threads.

When `threads.unknown` is above zero, say that many threads may be open or resolved: the host's API didn't say which. Review as if there were no threads unless the user says otherwise.

## Thread check

Used by Novel only and Re-review. Before the verdict, check each open thread against the new head. A thread blocks only when the head still has the problem it names and it was raised against this change. Add the blocking ones to the verdict line, as in `Not ready: 1 issue (2), 2 open threads.` The rest don't count toward the verdict. List each one under the verdict, one line per thread: `fixed at <short sha>: <file:line>, resolves on post` when the anchor's `mine` is true, `fixed at <short sha>: <file:line>, not yours` when it's false or null, `still open: <file:line>`, or `not from this change`. Only the `resolves on post` ones get resolved, and only when the findings post (references/posting.md, Resolve fixed threads): someone else's thread is theirs to close. When `mine` is null on every anchor, the user lookup failed: say so once, and resolve nothing.

## Re-review

The earlier rounds already reviewed the code up to `last_reviewed_sha`, which below is `<last>`. A full review every round finds new opinions on code nobody touched, and the rounds never end. So only new code gets a full review; old code is checked only for bugs that block the merge.

1. Fetch it: `git fetch <remote> <last>`. If the fetch fails, run a full review and say so on the `Reviewed:` line: `Full review: <short last> is no longer fetchable.` Otherwise set `<old>` to `git merge-base <remote>/<base_ref> <last>` and `<new>` to `git merge-base <remote>/<base_ref> <head_sha>`.
   - When `<old>` equals `<new>` and `git merge-base --is-ancestor <last> <head_sha>` exits zero, the branch only gained commits. The delta is `git diff <last>...<head_sha>`.
   - Otherwise the branch was rebased, force-pushed, or had its base merged in. Run `git range-diff <old>..<last> <new>..<head_sha>`. Its unchanged pairs (`=`) are already reviewed. When every pre-existing commit pairs with one on the new side (`=` or `!`, none dropped as `<`), the delta is the `!` and `>` commits only, plus every merge commit in `git rev-list --merges <new>..<head_sha>` (range-diff skips merges, so code added inside one shows no `>`). Write them into one diff file with one command: `git show --format= --remerge-diff --output=<file> <commits> -- <pathspecs>`, with §1's exclusions as the pathspecs. Base-only changes never enter the delta. Say so on the `Reviewed:` line: `Rebased onto <short new>; delta is the 2 changed commits.`
   - When any pre-existing commit drops out (`<`), or range-diff fails, the history was rewritten. Run a full review and say so: `Full review: <short last> history was rewritten.`
2. **Delta**: build its pack from the delta diff above, and pick reviewers from §3's rules sized on it. Its findings take every label. Skip this step when there are no `!`, `>`, or merge commits (don't build the file), or when the file is empty.
3. **Full PR**: build a second pack from the full PR diff and run one Bugs reviewer on it, with the thread anchors. From its batch, keep only Critical and Major issues. The rest go to the left-out file as `earlier code, not Critical or Major`, before §4, so nobody verifies them.
4. Run the Thread check above.
5. Verify both batches as in §4. Report as in §5, titled `Re-review since <short last>`. The `Reviewed:` line names both scopes: `delta <short last>..<short head> (3 files), full PR for Critical and Major bugs.` Continue numbering after `last_number` from `pr.py state`.

## Novel only

Use the mode's report from SKILL.md §5, titled `Supplemental review (<N> existing threads skipped)`, and add this above the mode's last line:

```text
Existing threads cover prior rounds; the findings above are novel only.
```

Run the Thread check above.

## Skip

The report is only the PR's state, from `scripts/pr.py state`:

```text
Context-only: <state> PR <ref>, head <short_sha>
Title: `<title>`
Author: `<author>`
Threads: <open> open, <resolved> resolved, <unknown> unknown (leave out when 0). Last review: <short last_reviewed_sha, or "none">.

No review run.
```

Then stop.
