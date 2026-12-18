# Posting findings as PR comments

Read this only when the user asks to post ("post these", "comment on the PR", "leave inline"). The default is still to report and stop.

Every command here uses `scripts/pr.py` in this skill's directory. Resolve it to an absolute path, and run it with the repo as the working directory, because `gh` and `glab` find the project from there. Run `python3 scripts/pr.py --help` if a flag is unclear.

## Contents

- Before the first post
- Post each finding
  - Post-merge
- Resolve fixed threads
- Approve
- Fix or remove a posted comment
- Downgrade or dismiss a posted finding

## Before the first post

- Post only through `scripts/pr.py`. When it refuses, never edit it and never post another way (a connector, an MCP tool, a raw API call). Say why it refused and offer what the refusal allows.
- Posting writes to a shared system. If the agent is in a read-only or planning mode, ask the user to leave it first.
- Use the head SHA from the preflight `state` call. Pass it as `--head` on every post. The script exits 3 when the PR has moved since the review. Then stop, say so, and offer to re-review the new head.
- The script exits 4 for a closed or merged PR. Offer, in this order: post anyway, which still notifies the author; an issue with the findings, filed by whatever files issues in this session; a follow-up change in Apply mode, if the code is the user's; or drop them. Post anyway only on an explicit yes, by rerunning with `--allow-closed`, and shape the posts as in Post-merge below. A draft is fine when the user asked.
- Re-check every `file:line` at the head: write the findings to a temp file and run `python3 <skill-dir>/scripts/check_quotes.py --rev <head> --base <base> <file>` as in §4, with ids matching the report's numbers. Hunks drift under rebase, and the file at head wins. Fix a `moved` line before posting. Don't post a `missing` one.
- Post the numbered findings inline except nitpicks and pre-existing ones. Nitpicks go in the summary (below), so a non-blocking comment never opens a thread the author must resolve. Pre-existing items post as one general comment unless the user said "no awareness". Left-out items (judgment calls, unverified, refuted) stay off the PR unless the user names them.

## Post each finding

Write each finding's body to its own temp file, and the summary's too (below). List every post in one JSON file, findings in report order and the summary last, and post them in one call. Don't loop over posts in the shell: one call checks every entry and the head before anything posts, and there's no loop variable to collide with one the shell owns (`path` in zsh is tied to `PATH`).

```json
[
  {"body_file": "/tmp/rc/1.md", "path": "src/store/tabs.ts", "line": "88"},
  {"body_file": "/tmp/rc/2.md", "path": "src/lib/retry.ts", "line": "1-40"},
  {"body_file": "/tmp/rc/3.md", "path": "src/store/tabs.ts", "line": "40"},
  {"body_file": "/tmp/rc/4.md", "path": "src/lib/load.ts", "line": "12", "removed": true},
  {"body_file": "/tmp/rc/summary.md"}
]
```

A finding with `removed` true carries it into its entry, so the comment lands on the deleted line (its `line` is the old file's).

```bash
python3 <skill-dir>/scripts/pr.py post <pr> --head <sha> --batch /tmp/rc/posts.json
```

The inline findings land the way a human review does, in one request with one notification. On GitHub they post as one review whose body is the summary. On GitLab they post as draft notes and then publish together, and the summary posts after as a general comment. It prints one JSON line per entry with its `index`: `posted` (`inline`, `general`, `review` for a GitHub summary, or `skipped`), `reason`, and the `id` the follow-up commands below take. A single comment (a late fix, one more finding) uses `--path <file> --line <N or N-M> --body-file <tmp>` (plus `--removed` for a finding with `removed` true) in place of `--batch`.

On GitLab, exit 7 means the user already has unpublished draft notes on the MR, and publishing would send those too. Nothing posted. Say so and ask them to publish or delete their drafts first; never delete them yourself.

- The body is the full finding as the report shows it: title, `file:line`, prose, the `Evidence:` line, and the `Fix:` line with its diff.
- Shape it for the host's markdown, not the report's. The title is `**3. <label> (<decorations>): Title**`, keeping the report number the summary points to. A comment stands alone without the report's group headings, so spell out `blocking` or `non-blocking` first among the decorations, as Conventional Comments does: `**1. issue (blocking): …**`, `**2. suggestion (blocking, yagni): …**`, `**4. nitpick (non-blocking): …**`. A Critical finding adds `critical` after it: `**1. issue (blocking, critical): …**`. A question counts toward the verdict, so it takes `blocking`: `**3. question (blocking): …**`. Nothing is indented. Put a blank line between parts: GitLab joins lines split by a single newline into one paragraph.

  ````markdown
  **1. issue (blocking): Fall back to the previous tab when the last one closes**

  `src/store/tabs.ts:88`

  Closing the last tab reads `next[index]`, which is past the end after the removal. The app is left with tabs open and none active.

  Evidence: `pnpm test tabs -t "closes last tab"` fails: expected "t2", received null.

  Fix: clamp the index to the new last tab.

  ```diff
  -  const active = next[index] ?? null;
  +  const active = next[Math.min(index, next.length - 1)] ?? null;
  ```
  ````
- A question posts as the report shows it: the question title and both `If` lines, so the author picks the side. When the user answered it ("2a" or "2b"), post only that side, with a command title like any finding. A design-choice question posts as its title and the one Answer line.
- A finding about a new test, with no line yet, anchors on the nearest sibling test and names it in the body ("sibling of `test_x`").
- A finding with no file (for example "the description is empty") leaves out `--path` and `--line` and becomes one general comment.
- A line outside the diff can't take an inline comment. The script posts a general comment instead, outside the review, and says why in `reason`. The body already names the `file:line`, so nothing is lost.
- On GitLab, after anything posts, the script adds the user to the MR's reviewers (comments alone don't put them there), keeping the existing ones, and prints one more line with no `index`: `{"reviewer": "added"}`, `"already"`, `"author"` (their own MR, left alone), or `"failed"` with a `reason`. On `failed` the comments still landed; say so in the report line and don't add the reviewer another way. GitHub prints no such line: an inline comment lists the user as a reviewer.
- A retry is safe: an identical comment at the same spot comes back as `"posted": "skipped"`.
- `--dry-run` prints what would be posted without posting it. Use it when the user wants to see the comments first.
- `pr.py post` starts every post, finding or summary, with `<!-- review-changes: <head_sha> -->`; don't write it in the body. The next preflight reads it to spot "already reviewed at this SHA", so a run that posts findings without a summary still counts.
- Post the summary comment unless the user said "no summary". Posting only some findings ("only blocking", "post 1-3") still posts the summary, with the verdict recounted over what was posted. On a closed or merged PR, the summary always posts, even after "no summary" (see Post-merge below).

The pre-existing items are one entry with no `path` or `line`, after the findings and before the summary. Its body starts `**Not from this PR, for awareness**`, then each item shaped like a finding, titled `**5. issue (non-blocking, pre-existing): …**`, with no `Recommended:` line. It doesn't count toward the summary's verdict. When the user declined the summary, the awareness entry is the batch's last entry with no path, and `pr.py` treats it as the summary: on GitHub it posts as the review body (`posted: review`). Report it as the awareness comment, not as a summary.

Unless the user declined it, the summary is the batch's last entry, with no `path` or `line`. The body, in order: the report's `Change:` line as written; the verdict, recounted over the posted findings, with nitpick numbers added (`2 nitpicks (4, 5).`); the resolved-threads line, when any will be resolved (Resolve fixed threads, below); `Reviewed at <short sha> against <sources>.`; then, when there are nitpicks, one collapsed `<details>` block holding each, shaped like an inline finding. Leave out the `Scope:` line, the Standards and Spec footer, the `Left out:` line, and the agent handoff line. Write the verdict's numbers plain: `pr.py` links each posted finding's number to its comment, before the summary posts on GitLab and by editing the review body right after on GitHub, and prints `{"linked": N}`. On `{"linked": "failed"}` the summary still landed with plain numbers; leave it. Put a blank line between parts, as in the findings, and keep the blank lines after `<summary>` and before `</details>`: without them neither host renders markdown inside the block.

`````markdown
Change: Closing a tab now picks a neighbour instead of leaving none active, and each tab remembers its caret so switching back restores it. Both live in the tabs store, with the caret as a new field on TabState.

Not ready: 1 issue (1), 1 suggestion (2). 1 question (3). 2 nitpicks (4, 5).

Reviewed at 1a2b3c4 against AGENTS.md and issue #41.

<details>
<summary>Nitpicks (2), non-blocking</summary>

**4. nitpick (non-blocking): Delete the comment that restates the code**

`src/store/tabs.ts:84`

`// remove the tab` sits above `next.splice(index, 1)` and adds nothing.

```diff
-  // remove the tab
   next.splice(index, 1);
```

**5. nitpick (non-blocking, naming): Rename `idx` to `index` to match the rest of the store**

`src/store/tabs.ts:102`

Every other function in `tabs.ts` uses `index`.

</details>
`````

### Post-merge

A batch posted with `--allow-closed` goes to a PR that can no longer be blocked, so drop the open-PR wording:

- Issues, suggestions, and questions take `follow-up` in place of `blocking`: `**1. issue (follow-up): …**`, `**2. suggestion (follow-up, yagni): …**`, `**3. question (follow-up): …**`. Nitpicks and pre-existing items keep their decorations.
- The summary always posts, so the post-merge context is never lost. Its verdict line becomes `Post-merge follow-ups:` and the numbers posted, with nitpicks as usual: `Post-merge follow-ups: 1-3. 2 nitpicks (4, 5).` Write `merged` or `closed` to match the PR: `Reviewed at 1a2b3c4 against AGENTS.md and issue #41, after the PR merged.`
- No `--approve`.

When the user declined the summary, the nitpicks still post, as one general entry after the awareness one, starting `**Nitpicks, non-blocking**` with the same items and no `<details>`. Being the batch's last entry with no path, `pr.py` treats it as the summary, as it does the awareness entry. Report it as the nitpicks comment.

Then report what landed in one block:

```text
Posted 6 to #285: 3 inline, 1 general (src/find.ts:52 is outside the diff), plus the summary with 2 nitpicks.
```

With threads resolved (below), end the line with `Resolved 2 fixed threads.`, and name any that failed: `Resolved 1 of 2 fixed threads (src/tabs.ts:88: <reason>).`

On GitLab, append the reviewer result when it isn't `already` or `author`: `Posted 3 to !482: 3 inline, plus the summary. Added you as a reviewer.`

When the user declined the summary:

```text
Posted 3 to #285: 3 inline (no summary posted).
```

## Resolve fixed threads

When the Thread check ran (a re-review, or Novel only), posting also closes the threads it marked `resolves on post`: ones the user started that the new head fixes. That's the reviewer's half of the loop, so it's the default; the user shouldn't have to ask twice. Skip it only on "no resolve"; posting some numbers ("post 1-3") still resolves them. Never resolve a thread marked `not yours`, `still open`, or `not from this change`, nor one whose `resolved` is null: the host didn't say it's open.

After the batch posts (it checks the head, so a moved PR stops here with nothing resolved), for each one, in order:

1. Reply with where it was fixed: `Fixed in <short sha>.`, written to a temp file, via `pr.py reply <pr> --comment <id> --body-file <tmp>`, plus `--allow-closed` when the batch used it.
2. `pr.py resolve <pr> --comment <id>`. Skip it when the reply failed, and report the thread as not resolved.

`<id>` is the anchor's `id` from `state`, with no `--general`. A failed reply or resolve doesn't undo the posts; report it and go on. The summary's verdict already leaves fixed threads out; add one line after it counting them: `Resolved <N> threads fixed at <short head_sha>.` When any thread fails to resolve, patch that line with `pr.py edit <pr> --comment <summary-id> --review --body-file <tmp>` (`--general` in place of `--review` when `post` said `general`, plus `--allow-closed` when the batch used it), changing only that line: recount it, or drop it when none resolved.

## Approve

Only when the user's own words ask for it ("approve", "post and approve"), and only on a `Ready.` verdict. On `Not ready:` or `Ready once answered:`, say what stands in the way instead.

Add `--approve` to the same `post --batch` call; it needs `--head`. "approve only" is a batch of just the summary. On GitHub the batch goes out as one APPROVE review whose body is the summary. On GitLab the MR is approved after the posts, pinned to the head. The script prints one more line with no `index`: `{"approved": true}`, or `"failed"` with a `reason`, in which case the comments still landed; say so and don't approve another way.

Exit 8 means the PR is the user's own, and nothing posted. Say so, and offer to post without approving.

The report line ends with `Approved.`:

```text
Posted 2 to #285: 2 inline, plus the summary. Approved.
```

## Fix or remove a posted comment

Pass the `id` from `post` as `--comment`, plus `--general` when `post` said `general`, or `--review` when it said `review`:

```bash
python3 <skill-dir>/scripts/pr.py edit <pr> --comment <id> --body-file <tmp>
python3 <skill-dir>/scripts/pr.py delete <pr> --comment <id>
```

A GitHub review's body takes `edit --review` only: GitHub can't delete a submitted review. To retract a summary there, edit it down to a line saying why.

To resolve or reply on a thread found by `state` rather than posted this run, pass its anchor's `id` as `--comment`, with no `--general`.

`reply` and `resolve` take `--general` on GitLab. A general comment there is a standard comment: it becomes a resolvable thread that `state` counts as open only once someone replies; before that there is nothing to resolve. On GitHub they refuse it, since a general comment there has no thread.

## Downgrade or dismiss a posted finding

When the user decides a posted finding no longer holds as scored (lower severity, not a real issue, already fixed elsewhere), do these, in order:

1. Reply on the finding's thread saying so, in a few words: `pr.py reply <pr> --comment <id> --body-file <tmp>`.
2. Resolve the thread: `pr.py resolve <pr> --comment <id>`.
3. If a summary was posted, patch it (the review body on GitHub, or the general comment on GitLab, that starts with the `<!-- review-changes: <sha> -->` marker) with `pr.py edit <pr> --comment <summary-id> --review --body-file <tmp>` (`--general` in place of `--review` when `post` said `general`), so its verdict still matches what the threads show: rewrite the verdict line only, leaving `Change:` and the rest as posted, recount it with the numbers plain (`pr.py edit` carries the old links over), and note the change in a few words, e.g. `Ready once answered: 2. (1 downgraded to a nitpick, resolved.)` Don't leave it stale.
