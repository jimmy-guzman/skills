# GitLab (`glab`)

Host commands for `submit-changes`. Read Gotchas before running anything.

## Contents

- Gotchas
- Lookups
- Templates
- Issues
- Existing MR diff
- Create
- Update
- Verify

## Gotchas

- **Pipe to `jq`.** Don't rely on a `--jq` flag; support varies by glab command and version.
- **JSON, not text.** Text layout changes between glab versions. The JSON shape is stable.
- **Always `--description-file`.** Never `--description "$(cat ...)"`. Shell quoting breaks on backticks and diff snippets.
- **Always `--yes`.** The skill already confirmed with the user. glab's own prompt hangs the call.
- **No `--draft` on update.** It flips a ready MR back to draft. The one exception is the next gotcha.
- **Changing `--title` on a draft MR needs `--draft` too.** GitLab tracks draft status via a `Draft:`/`WIP:` prefix on the title; `glab mr update` only re-adds that prefix when `--draft` or `--wip` is also passed, so a bare `--title` replacement silently drops it and takes the MR out of draft. Use the `draft` value already fetched for the current MR: if it's true and the title is changing, pass `--draft` alongside `--title`.
- **Uploading screenshots.** Use the images §3 captured or found in the session; ask the user for paths only when it has none. Uploads are project-scoped, so they work before the MR exists. Upload through `glab api`, which handles the host and auth, and use the returned `markdown` field in the body:

  ```bash
  glab api --method POST projects/:id/uploads --form "file=@before.png" | jq -r .markdown
  ```

  For a project other than the current one, replace `:id` with its URL-encoded path (`group%2Fproject`).

  Prefer this over `--attach`, which is experimental or absent depending on the glab version. No images yet: leave the placeholders and say so.

## Lookups

Run independent lookups as parallel calls in one turn. An error is a failed lookup: report it, never read it as "none found". For an MR in another project, add `-R <group>/<project>` to each `glab mr` and `glab issue` command below, pass `<group>/<project>` as the argument to `glab repo view`, and in `glab api` paths replace `:id` with the URL-encoded path (`group%2Fproject`).

MR for the current branch. An error saying no merge request was found means none exists. Any other error, such as an HTTP 401 or 403, is a failed lookup: stop and say so, never fall through to create mode.

```bash
glab mr view -F json \
  | jq '{iid, draft, title, description, target_branch, labels, web_url}'
```

MR by number or URL. Take the iid from `!482` or the URL's trailing number:

```bash
glab mr view <iid> -F json \
  | jq '{iid, draft, title, description, target_branch, source_branch, labels, web_url}'
```

Default branch:

```bash
glab repo view -F json | jq -r '.default_branch'
```

Your open MR branches (stacked-branch check):

```bash
glab mr list --author=@me -F json | jq -r '.[].source_branch'
```

Recent merged title shapes, bots excluded (also drop access-token users named `*_bot_*`). Each title prints as its prefix and `Abc` or `abc` for the case of its first word, never its words, so a draft can't copy their length or wording:

```bash
glab mr list --merged --per-page=20 -F json \
  | jq -r '.[] | select(.author.username | test("(^|[_-])bot([_-]|$)|renovate|dependabot"; "i") | not) | .title' \
  | head -10 \
  | jq -R -r '. as $t | ($t | gsub("[A-Z][A-Z0-9]+-[0-9]+"; "TICKET-N") | gsub("\\([^)]*\\)"; "(scope)")) as $s | ([$s | capture("^(?<p>\\[?(?:TICKET-N\\]?:? )?(?:[a-z]+(?:\\(scope\\))?!?: )?[^\\p{L}\\p{N}`]*)(?<c>.)")] | if length > 0 then .[0].p + (if .[0].c | test("\\p{Lu}") then "Abc" elif .[0].c | test("\\p{Ll}") then "abc" else .[0].c end) + "..." else "?" end) + (if $t | test("`") then " (backticks)" else "" end)' \
  | sort | uniq -c | sort -rn
```

Ticket link base:

```bash
glab mr list --merged --per-page=20 -F json \
  | jq -r '.[].description // empty' \
  | grep -oE 'https?://[^ )>]+/[A-Z][A-Z0-9]+-[0-9]+' \
  | sed -E 's|[A-Z][A-Z0-9]+-[0-9]+$||' \
  | sort | uniq -c | sort -rn | head -1
```

Your recent metadata:

```bash
glab mr list --author=@me --merged --per-page=10 -F json \
  | jq '[.[] | {labels, assignees: [.assignees[]?.username], reviewers: [.reviewers[]?.username]}]'
```

Issue details: `glab issue view <n> -F json | jq '{title, description}'`.

## Templates

GitLab applies the project-level default (set in project settings) over `Default.md` in the UI, so check it first. First hit wins:

1. Project-level default template, if the API exposes it (`merge_requests_template` is Premium/Ultimate only, so an empty value on Free is not proof that nothing is set):

   ```bash
   glab api projects/:id | jq -r '.merge_requests_template // empty'
   ```

2. `.gitlab/merge_request_templates/Default.md` (any case). GitLab falls back to this one when no project default is set.
3. Exactly one file in `.gitlab/merge_request_templates/`: use it. Several and none is the default: ask which.

**Another project** (describe mode). Read the same sources from the host, in the same order. `<project>` is the URL-encoded path (`group%2Fproject`):

```bash
glab api "projects/<project>" | jq -r '.merge_requests_template // empty'
glab api "projects/<project>/repository/tree?path=.gitlab/merge_request_templates" | jq -r '.[].name'
glab api "projects/<project>/repository/files/.gitlab%2Fmerge_request_templates%2F<name>/raw?ref=<default-branch>"
```

## Issues

`#123` links automatically. Close keywords: `Closes`, `Fixes`, `Resolves`.

## Existing MR diff

```bash
glab mr diff <iid>
glab api "projects/:id/merge_requests/<iid>/commits" \
  | jq -r '.[] | "\(.short_id) \(.title)\n\(.message)"'
glab api "projects/:id/merge_requests/<iid>/diffs?per_page=100" \
  | jq -r '.[].new_path' > <tmp>/PR_FILES.txt
```

## Create

```bash
glab mr create --yes \
  --draft \
  --source-branch <branch> \
  --target-branch <target> \
  --title "<title>" \
  --description-file <tmp>/PR_BODY.md \
  --assignee @me \
  --label "<a>,<b>"
```

Drop `--draft` when draft is false. Drop `--assignee` and `--label` when detection found nothing.

Fork workflow: push to the fork, then create with `-R <upstream>`, `--head <fork-namespace>/<project>`, and `--source-branch <branch>`. `--head` names the fork project, not a branch.

## Update

```bash
echo >> <tmp>/PR_BODY.md
glab mr view <iid> -F json | jq -r '.description // empty' \
  | awk '/^<!-- This is an auto-generated comment/,/^<!-- end of auto-generated comment/' >> <tmp>/PR_BODY.md
glab mr update <iid> --yes --description-file <tmp>/PR_BODY.md
```

The fetch and awk carry every bot span from the live body; skip neither, even for a one-line touch-up. Add `--title` or `--label` only if the user approved changing them. Changing the title on a draft MR: pass `--draft` alongside it (see Gotchas) so it stays draft.

## Verify

```bash
glab mr view <iid> -F json | jq '{iid, title, draft, target_branch, sha, web_url}'
```

`sha` is the MR's head commit; it must equal `git rev-parse HEAD` on create and update.
