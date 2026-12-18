#!/usr/bin/env python3
"""Read PR state and post, fix, and resolve review comments on GitHub or GitLab.

Wraps gh and glab so the skill gets the same JSON from both providers.
Run it with the repo as the working directory. Stdlib only.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import quote, urlparse

USAGE = """\
Usage:
  pr.py state <pr> [--provider P] [--repo R] [--host H]
  pr.py post  <pr> --body-file F [--path P --line N[-M] [--removed]] [--head SHA]
              [--allow-closed] [--dry-run]
              [--provider P] [--repo R] [--host H]
  pr.py post  <pr> --batch FILE [--head SHA [--approve]] [--allow-closed] [--dry-run]
  pr.py edit    <pr> --comment ID --body-file F [--general | --review] [--allow-closed] [--dry-run]
  pr.py delete  <pr> --comment ID [--general] [--allow-closed] [--dry-run]
  pr.py reply   <pr> --comment ID --body-file F [--general] [--allow-closed] [--dry-run]
  pr.py resolve <pr> --comment ID [--general] [--dry-run]

<pr> is a number (285), a ref (#285, !482), or a PR/MR URL.
--removed anchors on deleted lines: --line is then the old file's line
number (GitHub side LEFT, GitLab old_line). Without --path, post writes one
general comment. Every post starts with
<!-- review-changes: <head_sha> -->, which state reads into reviewed_shas.

state prints one JSON object:
  provider, ref, state (open|closed|merged), draft, head_sha, base_ref, title,
  author, body (the PR description), threads {open, resolved, unknown, anchors[]},
  reviewed_shas[], reviewed_at_head, last_reviewed_sha (newest marker, or null),
  last_number (highest **N. title in review-changes posts, or 0),
  files [{path, additions, deletions}]
GitHub's REST API has no resolved flag, so resolved comes from GraphQL. Where
GraphQL is blocked, state still works: each anchor's resolved is null and
threads.unknown counts them. resolve needs GraphQL and fails where it's blocked.
Each anchor's mine is true when you started the thread, so a re-review
resolves only its own; it's null when the user lookup fails.
On GitLab, an anchor is outdated when its diff position was taken at a head
other than the MR's current one. Each anchor's id is the one reply and
resolve take: the thread's first comment id on GitHub, the discussion id on
GitLab.

post prints one JSON object:
  posted (inline|general|skipped), reason, id
On GitLab, once anything posts, one more line follows with no index:
  {"reviewer": "added"|"already"|"author"|"failed", "reason"?}

--approve (with --batch and --head) also approves the PR at that head.
  GitHub: the batch goes out as one APPROVE review, even with no inline
  comments, and the summary is its body.
  GitLab: after the posts, the MR is approved pinned to --head.
Refuses with exit 8, before anything posts, when you wrote the PR. Prints
one more line with no index: {"approved": true|"dry-run"|"failed", "reason"?};
on failed the comments still landed.

--batch posts a whole review in one call, so no shell loop is needed. FILE is
a JSON list of {"body_file": F, "path": P, "line": "N[-M]"} objects, plus
"removed": true for a deleted line; leave path and line out for a general
comment. The last entry with no path is the
summary. Every entry and the head are checked before anything posts.
  GitHub: the inline comments land as one review (one request, one
  notification), with the summary as its body (posted: "review").
  GitLab: each inline comment is a draft note, then all are published at
  once; the summary posts after as a general comment. Refuses with exit 7 if
  you already have unpublished draft notes on the MR, since publishing would
  send them too.
The summary's verdict line links each posted finding's number to its comment
(the numbers in parentheses, and the list before the first period on a
`Ready once answered:` or post-merge line): GitLab before the
summary posts, GitHub by editing the review body right after. Prints one more
line with no index when it linked any: {"linked": N}, or "failed" with a
reason, in which case the review still landed with plain numbers.
A line outside the diff becomes its own general comment, a second apart per
GitHub's rate-limit guidance. Prints one JSON object per entry, one per
line, in the single-post shape plus "index"; lines may come out of order.

edit, delete, reply, and resolve take the id that post returned. Pass
--general when post said "general", and --review when it said "review"
(edit only: a submitted GitHub review can't be deleted). On GitHub, reply
and resolve work on inline comments only; on GitLab they take --general, but a
general comment becomes a resolvable thread only once someone replies. Each prints one JSON object:
  <command> (true|dry-run), id

post, edit, delete, and reply refuse a closed or merged PR by default and
exit 4. Pass --allow-closed only when the user explicitly asked to write
on that PR.

Exit codes:
  0 ok (including a skipped duplicate)
  2 bad arguments
  3 head moved: the PR head is not --head; re-review before posting
  4 PR is closed or merged and --allow-closed wasn't passed; nothing posted
  5 gh/glab call failed (auth, network, not found); stderr says which
  6 reply or resolve found no thread for --comment, or resolve found an
    unreplied GitLab general comment, which isn't resolvable yet
  7 --batch on GitLab found your own unpublished draft notes; nothing posted
  8 --approve on your own PR; nothing posted

Examples:
  pr.py state 285
  pr.py state https://gitlab.example.com/grp/app/-/merge_requests/482
  pr.py post 285 --head 1a2b3c4 --path src/tabs.ts --line 88 \\
      --body-file /tmp/f1.md
  pr.py post 285 --head 1a2b3c4 --batch /tmp/findings.json
  pr.py post 285 --head 1a2b3c4 --batch /tmp/findings.json --approve
  pr.py post !482 --body-file /tmp/general.md --dry-run
  pr.py reply 285 --comment 991 --body-file /tmp/downgrade.md
  pr.py resolve 285 --comment 991
"""

MARKER = "<!-- review-changes: {} -->"
MARKER_RE = re.compile(r"<!--\s*review-changes:\s*([0-9a-f]{7,40})\s*-->\n?")
LINK_RE = re.compile(r"\[(\d+)\]\(https?://[^)\s]*\)")
VERDICT_RE = re.compile(r"^(Not ready:|Ready once answered:|Ready\.|Post-merge follow-ups:)(.*)$",
                        re.MULTILINE)
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# GitHub asks for at least a second between content-creating requests to stay under
# its secondary rate limit; GitLab gets the same pacing. REVIEW_PR_WRITE_PAUSE overrides
# it (tests set 0).
WRITE_PAUSE = float(os.environ.get("REVIEW_PR_WRITE_PAUSE", "1"))


class Fail(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def run(cmd, stdin=None, env=None):
    try:
        p = subprocess.run(
            cmd, input=stdin, capture_output=True, text=True,
            env={**os.environ, **(env or {})},
        )
    except FileNotFoundError:
        raise Fail(5, f"{cmd[0]} is not installed")
    if p.returncode != 0:
        detail = (p.stderr or p.stdout).strip().splitlines()
        raise Fail(5, f"{' '.join(cmd[:3])} failed: {' '.join(detail[-3:])}")
    return p.stdout


# Target resolution -------------------------------------------------------


def parse_target(raw, provider, repo, host):
    raw = raw.strip()
    m = re.match(r"^[#!]?(\d+)$", raw)
    if m:
        number = int(m.group(1))
        if not provider:
            provider = "gitlab" if raw.startswith("!") else detect_provider()
        return provider, repo, host, number

    u = urlparse(raw)
    if not u.scheme or not u.netloc:
        raise Fail(2, f"can't read PR reference {raw!r}; pass a number, #n, !n, or a URL")
    path = u.path.strip("/")
    m = re.match(r"^(.+?)/-/merge_requests/(\d+)", path)
    if m:
        return provider or "gitlab", repo or m.group(1), host or u.netloc, int(m.group(2))
    m = re.match(r"^([^/]+/[^/]+)/pull/(\d+)", path)
    if m:
        return provider or "github", repo or m.group(1), host or u.netloc, int(m.group(2))
    raise Fail(2, f"{raw!r} is not a GitHub pull or GitLab merge request URL")


def detect_provider():
    try:
        remotes = run(["git", "remote", "-v"])
    except Fail:
        raise Fail(2, "not in a git repo; pass --provider or a PR URL")
    if "github" in remotes:
        return "github"
    if "gitlab" in remotes:
        return "gitlab"
    raise Fail(2, "can't tell GitHub from GitLab from the remotes; pass --provider")


# Diff parsing ------------------------------------------------------------


def commentable_lines(patch):
    """Map each new-side line inside a hunk to its old-side line, plus the deleted old lines.

    Added lines map to None. Context lines map to their old line number,
    which GitLab needs to anchor a comment on an unchanged line. Returns
    (lines, removed), removed being the old-side numbers of deleted lines.
    """
    lines, removed, old, new = {}, set(), None, None
    for text in (patch or "").splitlines():
        h = HUNK_RE.match(text)
        if h:
            old, new = int(h.group(1)), int(h.group(2))
            continue
        if new is None or text.startswith("\\"):
            continue
        if text.startswith("+"):
            lines[new] = None
            new += 1
        elif text.startswith("-"):
            removed.add(old)
            old += 1
        else:
            lines[new] = old
            old += 1
            new += 1
    return lines, removed


def norm(body):
    return MARKER_RE.sub("", body or "").strip()


def same(body):
    """A body as the duplicate check compares it: no marker, and a linked `[3](url)` back to `3`,
    so a retry still matches a summary whose verdict was linked after it posted."""
    return LINK_RE.sub(r"\1", norm(body))


def item_number(body):
    """The report number of a finding's body (`**3. issue ...`), or None."""
    m = re.match(r"\*\*(\d+)\.", norm(body))
    return m and m.group(1)


def link_numbers(text, links):
    return re.sub(r"(?<![\w\[])(\d+)(?![\w\]])",
                  lambda m: f"[{m[1]}]({links[m[1]]})" if m[1] in links else m[0], text)


def link_verdict(body, links):
    """Turn the finding numbers on the summary's verdict line into links to their comments:
    the numbers in parentheses, and on a questions-only or post-merge line the list before the
    first period."""
    def fix(m):
        head, rest = m[1], LINK_RE.sub(r"\1", m[2])  # relinking a linked line changes nothing
        lead = ""
        if head.startswith(("Ready once", "Post-merge")):
            lead, dot, rest = rest.partition(".")
            lead = link_numbers(lead, links) + dot
        return head + lead + re.sub(r"\(([^()]*)\)", lambda p: f"({link_numbers(p[1], links)})", rest)
    return VERDICT_RE.sub(fix, body, count=1)


def keep_marker(old, body):
    """An edit replaces the whole body; carry the old marker over so state still counts the post,
    and the old verdict links, which post added after the body was written."""
    links = dict(re.findall(r"\[(\d+)\]\((https?://[^)\s]*)\)", old or ""))
    body = link_verdict(body, links) if links else body
    m = MARKER_RE.search(old or "")
    return f"{MARKER.format(m.group(1))}\n{norm(body)}" if m else body


def patch_counts(patch):
    """Count added/removed lines in a unified diff hunk body."""
    added = removed = 0
    for text in (patch or "").splitlines():
        if text.startswith(("+++", "---")):
            continue
        if text.startswith("+"):
            added += 1
        elif text.startswith("-"):
            removed += 1
    return added, removed


# GitHub -----------------------------------------------------------------

def group_threads(comments):
    """Review comments as threads, oldest first. GitHub points every reply at the thread's
    first comment, so that id keys the thread even after the first comment is deleted."""
    threads = {}
    for c in sorted(comments, key=lambda c: c["id"]):
        threads.setdefault(c.get("in_reply_to_id") or c["id"], []).append(c)
    return list(threads.values())


def match(known, notes):
    """The GraphQL thread whose first comment is any of these notes, or {}."""
    return next((known[n["id"]] for n in notes if n["id"] in known), {})


def rest_outdated(c):
    """REST drops line from a line comment the diff moved past; file comments never have one."""
    return c.get("subject_type", "line") == "line" and c.get("line") is None


# REST has no resolved flag and no way to resolve a thread, so those two come from
# GraphQL; everything else is REST, so state still works where GraphQL is blocked.
GH_THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { id isResolved comments(first: 1) { nodes { databaseId } } }
      }
    }
  }
}
"""


class GitHub:
    def __init__(self, repo, host, number):
        self.number = number
        self.env = {}
        if repo:
            self.env["GH_REPO"] = f"{host}/{repo}" if host else repo
        self.host = ["--hostname", host] if host else []

    def api(self, *args, body=None):
        cmd = ["gh", "api", *self.host, *args]
        if body is not None:
            cmd += ["--input", "-"]
        out = run(cmd, stdin=json.dumps(body) if body is not None else None, env=self.env)
        return json.loads(out) if out.strip() else None

    def pages(self, endpoint):
        pages = self.api(endpoint, "--paginate", "--slurp")
        return [item for page in pages for item in page]

    def thread_map(self):
        """Thread node id and resolved, keyed by the thread's first comment id."""
        out, after = {}, []
        while True:
            data = self.api("graphql", "-F", "owner={owner}", "-F", "name={repo}",
                            "-F", f"number={self.number}", *after,
                            "-f", f"query={GH_THREADS_QUERY}")
            page = data["data"]["repository"]["pullRequest"]["reviewThreads"]
            for t in page["nodes"]:
                first = t["comments"]["nodes"]
                if first:
                    out[first[0]["databaseId"]] = {"id": t["id"], "resolved": t["isResolved"]}
            if not page["pageInfo"]["hasNextPage"]:
                return out
            after = ["-f", f"after={page['pageInfo']['endCursor']}"]

    def state(self, me=None):
        base = "repos/{owner}/{repo}"
        pr = self.api(f"{base}/pulls/{self.number}")
        try:
            known = self.thread_map()
        except Fail:
            known = {}
        threads = group_threads(self.pages(f"{base}/pulls/{self.number}/comments"))
        bodies = [(t[0].get("created_at"), t[0]["body"]) for t in threads]
        bodies += [(c.get("created_at"), c["body"])
                   for c in self.pages(f"{base}/issues/{self.number}/comments")]
        bodies += [(r.get("submitted_at"), r.get("body") or "")
                   for r in self.pages(f"{base}/pulls/{self.number}/reviews")]
        anchors = []
        for notes in threads:
            c, t = notes[0], match(known, notes)
            anchors.append({
                "id": c["id"],
                "mine": None if me is None else (c.get("user") or {}).get("login") == me,
                "path": c["path"],
                "line": c.get("line") or c.get("original_line"),
                # None when GraphQL is unavailable: unknown, not open.
                "resolved": t.get("resolved"),
                "outdated": rest_outdated(c),
                "first_line": first_line(c["body"]),
            })
        return {
            "state": "merged" if pr.get("merged_at") else pr["state"],
            "draft": bool(pr.get("draft")),
            "head_sha": pr["head"]["sha"],
            "base_ref": pr["base"]["ref"],
            "title": pr["title"],
            "body": pr.get("body") or "",
            "author": (pr.get("user") or {}).get("login"),
            "anchors": anchors,
            "bodies": bodies,
            "files": self.file_counts(),
            "ref": f"#{self.number}",
            "web_url": pr.get("html_url"),
        }

    def pr_files(self):
        return self.pages(f"repos/{{owner}}/{{repo}}/pulls/{self.number}/files")

    def files(self):
        out = {}
        for f in self.pr_files():
            lines, removed = commentable_lines(f.get("patch"))
            out[f["filename"]] = {"lines": lines, "removed": removed,
                                  "old_path": f.get("previous_filename", f["filename"])}
        return out

    def file_counts(self):
        return [{"path": f["filename"], "additions": f.get("additions", 0),
                 "deletions": f.get("deletions", 0)} for f in self.pr_files()]

    SUMMARY = "review"

    def me(self):
        """The poster's login, or None when the user call fails."""
        try:
            return (self.api("user") or {}).get("login")
        except Fail:
            return None

    def is_author(self, ctx):
        return self.api("user")["login"] == ctx["author"]

    def approve(self, _ctx):
        return None  # the batch review already carried event APPROVE

    def add_reviewer(self):
        return None  # GitHub lists whoever leaves a review; a general comment alone isn't worth a request

    def existing(self):
        seen = set()
        for c in self.pages(f"repos/{{owner}}/{{repo}}/pulls/{self.number}/comments"):
            seen.add((c["path"], c.get("line") or c.get("original_line"), same(c["body"])))
        for c in self.pages(f"repos/{{owner}}/{{repo}}/issues/{self.number}/comments"):
            seen.add((None, None, same(c["body"])))
        for r in self.pages(f"repos/{{owner}}/{{repo}}/pulls/{self.number}/reviews"):
            if r.get("body"):
                seen.add((None, None, same(r["body"])))
        return seen

    @staticmethod
    def comment_payload(path, start, end, body, old):
        side = "LEFT" if old.get("removed") else "RIGHT"
        payload = {"body": body, "path": path, "line": end, "side": side}
        if start != end:
            payload.update(start_line=start, start_side=side)
        return payload

    def post_inline(self, ctx, path, start, end, body, old):
        payload = {**self.comment_payload(path, start, end, body, old), "commit_id": ctx["head_sha"]}
        return self.api("-X", "POST", f"repos/{{owner}}/{{repo}}/pulls/{self.number}/comments",
                        body=payload)["id"]

    def post_review(self, ctx, comments, summary, event="COMMENT"):
        """Every inline comment as one review, summary as its body. Returns (review id, comment ids)."""
        payload = {"commit_id": ctx["head_sha"], "event": event,
                   "body": summary or MARKER.format(ctx["head_sha"]),
                   "comments": [self.comment_payload(c["path"], *c["anchor"][:2], c["body"], c["anchor"][2])
                                for c in comments]}
        base = f"repos/{{owner}}/{{repo}}/pulls/{self.number}/reviews"
        rid = self.api("-X", "POST", base, body=payload)["id"]
        if not comments:
            return rid, []
        made = {(m["path"], norm(m["body"])): m["id"] for m in self.pages(f"{base}/{rid}/comments")}
        return rid, [made.get((c["path"], norm(c["body"]))) for c in comments]

    def edit_review(self, rid, body):
        url = f"repos/{{owner}}/{{repo}}/pulls/{self.number}/reviews/{rid}"
        self.api("-X", "PUT", url, body={"body": keep_marker(self.api(url).get("body"), body)})
        return rid

    def post_general(self, ctx, body):
        return self.api("-X", "POST", f"repos/{{owner}}/{{repo}}/issues/{self.number}/comments",
                        body={"body": body})["id"]

    @staticmethod
    def link(ctx, cid, general):
        """The comment's web link, for the summary's verdict line."""
        return f"{ctx['web_url']}#{'issuecomment-' if general else 'discussion_r'}{cid}"

    def comment_url(self, cid, general):
        return f"repos/{{owner}}/{{repo}}/{'issues' if general else 'pulls'}/comments/{cid}"

    def edit(self, cid, body, general):
        url = self.comment_url(cid, general)
        self.api("-X", "PATCH", url, body={"body": keep_marker(self.api(url).get("body"), body)})
        return cid

    def delete(self, cid, general):
        self.api("-X", "DELETE", self.comment_url(cid, general))
        return cid

    def reply(self, cid, body, _general=False):
        return self.api("-X", "POST", f"repos/{{owner}}/{{repo}}/pulls/{self.number}/comments/{cid}/replies",
                        body={"body": body})["id"]

    def resolve(self, cid, _general=False):
        t = self.thread_map().get(int(cid)) if str(cid).isdigit() else None
        if not t:
            raise Fail(6, f"no review thread starts with comment {cid}")
        self.api("graphql", "-f",
                 f'query=mutation {{ resolveReviewThread(input: {{threadId: "{t["id"]}"}}) '
                 '{ thread { isResolved } } }')
        return t["id"]


# GitLab -----------------------------------------------------------------


class GitLab:
    def __init__(self, repo, host, number):
        self.number = number
        self.project = quote(repo, safe="") if repo else ":fullpath"
        self.host = ["--hostname", host] if host else []
        self.mr = f"projects/{self.project}/merge_requests/{number}"
        self.first_notes = {}  # discussion id -> its first note id, filled by post_review

    def api(self, *args, body=None):
        cmd = ["glab", "api", *self.host, *args]
        if body is not None:
            cmd += ["-H", "Content-Type: application/json", "--input", "-"]
        out = run(cmd, stdin=json.dumps(body) if body is not None else None)
        return json.loads(out) if out.strip() else None

    def pages(self, endpoint):
        out = run(["glab", "api", *self.host, endpoint, "--paginate", "--output", "ndjson"])
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def mr_object(self):
        return self.api(self.mr)

    def state(self, me=None):
        mr = self.mr_object()
        discussions = self.pages(f"{self.mr}/discussions")
        anchors, bodies = [], []
        for d in discussions:
            notes = d.get("notes") or []
            bodies += [(n.get("created_at"), n.get("body", "")) for n in notes]
            first = notes[0] if notes else {}
            if not first.get("resolvable"):
                continue
            pos = first.get("position") or {}
            anchors.append({
                "id": d["id"],
                "mine": None if me is None else (first.get("author") or {}).get("id") == me,
                "path": pos.get("new_path") or pos.get("old_path"),
                "line": pos.get("new_line") or pos.get("old_line"),
                "resolved": bool(first.get("resolved")),
                "outdated": bool(pos.get("head_sha")) and pos["head_sha"] != mr["sha"],
                "first_line": first_line(first.get("body", "")),
            })
        state = {"opened": "open", "locked": "open"}.get(mr["state"], mr["state"])
        return {
            "state": state,
            "draft": bool(mr.get("draft", mr.get("work_in_progress"))),
            "head_sha": mr["sha"],
            "base_ref": mr["target_branch"],
            "title": mr["title"],
            "body": mr.get("description") or "",
            "author": (mr.get("author") or {}).get("username"),
            "author_id": (mr.get("author") or {}).get("id"),
            "anchors": anchors,
            "bodies": bodies,
            "files": self.file_counts(),
            "ref": f"!{self.number}",
            "web_url": mr.get("web_url"),
            "diff_refs": mr.get("diff_refs"),
        }

    def mr_diffs(self):
        try:
            return self.pages(f"{self.mr}/diffs")
        except Fail:
            return (self.api(f"{self.mr}/changes") or {}).get("changes", [])

    def files(self):
        out = {}
        for d in self.mr_diffs():
            lines, removed = commentable_lines(d.get("diff"))
            out[d["new_path"]] = {"lines": lines, "removed": removed,
                                  "old_path": d.get("old_path", d["new_path"])}
        return out

    def file_counts(self):
        out = []
        for d in self.mr_diffs():
            added, removed = patch_counts(d.get("diff"))
            out.append({"path": d["new_path"], "additions": added, "deletions": removed})
        return out

    def existing(self):
        seen = set()
        for d in self.pages(f"{self.mr}/discussions"):
            for n in d.get("notes") or []:
                pos = n.get("position") or {}
                seen.add((pos.get("new_path"), pos.get("new_line") or pos.get("old_line"),
                          same(n.get("body"))))
        return seen

    SUMMARY = "general"

    def me(self):
        """The poster's user id, or None when the user call fails."""
        try:
            return (self.api("user") or {}).get("id")
        except Fail:
            return None

    def is_author(self, ctx):
        return self.api("user")["id"] == ctx.get("author_id")

    def approve(self, ctx):
        """Approve pinned to the reviewed head; GitLab refuses if the MR moved since."""
        self.api("-X", "POST", f"{self.mr}/approve", body={"sha": ctx["head_sha"]})

    def add_reviewer(self):
        """Add the poster to the MR's reviewers, keeping the rest. Comments alone don't."""
        me = self.api("user")["id"]
        mr = self.mr_object()
        if (mr.get("author") or {}).get("id") == me:
            return "author"
        ids = [r["id"] for r in mr.get("reviewers") or []]
        if me in ids:
            return "already"
        mr = self.api("-X", "PUT", self.mr, body={"reviewer_ids": ids + [me]}) or {}
        if me not in [r["id"] for r in mr.get("reviewers") or []]:
            raise Fail(5, "GitLab didn't keep you as a reviewer (this tier may allow only one)")
        return "added"

    @staticmethod
    def position(ctx, path, end, old):
        refs = ctx.get("diff_refs") or {}
        position = {
            "position_type": "text",
            "base_sha": refs.get("base_sha"),
            "start_sha": refs.get("start_sha"),
            "head_sha": refs.get("head_sha"),
            "old_path": old["old_path"],
            "new_path": path,
        }
        if old.get("removed"):
            position["old_line"] = end
        else:
            position["new_line"] = end
        if old["old_line"] is not None:
            position["old_line"] = old["old_line"]
        return position

    def post_inline(self, ctx, path, _start, end, body, old):
        res = self.api("-X", "POST", f"{self.mr}/discussions",
                       body={"body": body, "position": self.position(ctx, path, end, old)})
        return res["id"]

    def post_review(self, ctx, comments, _summary, _event="COMMENT"):
        """Every inline comment as a draft note, then one bulk publish. Returns (None, discussion ids).

        bulk_publish sends all of the user's drafts on the MR, so pending drafts made elsewhere stop it.
        The summary isn't passed to bulk_publish (its `note` param is newer); the caller posts it."""
        if self.pages(f"{self.mr}/draft_notes"):
            raise Fail(7, f"you have unpublished draft notes on !{self.number}; publishing would "
                          "send them too. Publish or delete them first. Nothing posted")
        made = []
        try:
            for c in comments:
                start, end, old = c["anchor"]
                made.append(self.api("-X", "POST", f"{self.mr}/draft_notes", body={
                    "note": c["body"], "position": self.position(ctx, c["path"], end, old)})["id"])
            self.api("-X", "POST", f"{self.mr}/draft_notes/bulk_publish")
        except Fail:
            for d in made:
                try:
                    self.api("-X", "DELETE", f"{self.mr}/draft_notes/{d}")
                except Fail:
                    pass
            raise
        found = {}
        for d in self.pages(f"{self.mr}/discussions"):
            first = (d.get("notes") or [{}])[0]
            pos = first.get("position") or {}
            found[(pos.get("new_path"), pos.get("new_line") or pos.get("old_line"),
                   norm(first.get("body")))] = d["id"]
            self.first_notes[d["id"]] = first.get("id")
        return None, [found.get((c["path"], c["anchor"][1], norm(c["body"]))) for c in comments]

    def post_general(self, ctx, body):
        return self.api("-X", "POST", f"{self.mr}/notes", body={"body": body})["id"]

    def link(self, ctx, cid, general):
        """The comment's web link, for the summary's verdict line. An inline id is a discussion id."""
        nid = cid if general else self.first_notes.get(cid)
        return nid and f"{ctx['web_url']}#note_{nid}"

    # An inline id is a discussion id; a general id is a note id.
    def note_id(self, cid, general):
        return cid if general else self.api(f"{self.mr}/discussions/{cid}")["notes"][0]["id"]

    def edit(self, cid, body, general):
        nid = self.note_id(cid, general)
        url = f"{self.mr}/notes/{nid}"
        self.api("-X", "PUT", url, body={"body": keep_marker(self.api(url).get("body"), body)})
        return nid

    def delete(self, cid, general):
        nid = self.note_id(cid, general)
        self.api("-X", "DELETE", f"{self.mr}/notes/{nid}")
        return nid

    # A general note is a standard comment: GitLab makes it a resolvable thread, and state counts it, only once someone replies.
    def discussion(self, cid):
        for d in self.pages(f"{self.mr}/discussions"):
            if any(str(n.get("id")) == str(cid) for n in d.get("notes") or []):
                return d
        raise Fail(6, f"no discussion holds note {cid}")

    def reply(self, cid, body, general=False):
        did = self.discussion(cid)["id"] if general else cid
        return self.api("-X", "POST", f"{self.mr}/discussions/{did}/notes",
                        body={"body": body})["id"]

    def resolve(self, cid, general=False):
        if not general:
            did = cid
        else:
            d = self.discussion(cid)
            did = d["id"]
            if not d["notes"][0].get("resolvable"):
                raise Fail(6, f"thread {did} is not resolvable until someone replies")
        self.api("-X", "PUT", f"{self.mr}/discussions/{did}", body={"resolved": True})
        return did


def first_line(body):
    text = norm(body)
    line = text.splitlines()[0] if text else ""
    return line[:120]


# Commands ---------------------------------------------------------------


def client(args):
    provider, repo, host, number = parse_target(args.pr, args.provider, args.repo, args.host)
    if provider not in ("github", "gitlab"):
        raise Fail(2, f"--provider must be github or gitlab, got {provider!r}")
    return (GitHub if provider == "github" else GitLab)(repo, host, number), provider


def review_marks(bodies):
    """(time, sha) for every review marker, oldest first. ISO 8601 times sort as text."""
    return sorted((t or "", m) for t, b in bodies for m in MARKER_RE.findall(b or ""))


def last_number(bodies):
    """Highest `**N.` item title in review-changes posts, so a re-review keeps numbering past it."""
    return max((int(n) for _, b in bodies if MARKER_RE.search(b or "")
                for n in re.findall(r"^\*\*(\d+)\.", norm(b), re.MULTILINE)), default=0)


def cmd_state(args):
    c, provider = client(args)
    s = c.state(me=c.me())
    marks = review_marks(s["bodies"])
    reviewed = sorted({m for _, m in marks})
    head = s["head_sha"]
    print(json.dumps({
        "provider": provider,
        "ref": s["ref"],
        "state": s["state"],
        "draft": s["draft"],
        "head_sha": head,
        "base_ref": s["base_ref"],
        "title": s["title"],
        "author": s["author"],
        "body": s["body"],
        "threads": {
            "open": sum(1 for a in s["anchors"] if a["resolved"] is False),
            "resolved": sum(1 for a in s["anchors"] if a["resolved"]),
            "unknown": sum(1 for a in s["anchors"] if a["resolved"] is None),
            "anchors": s["anchors"],
        },
        "reviewed_shas": reviewed,
        "reviewed_at_head": any(head.startswith(r) or r.startswith(head) for r in reviewed),
        "last_reviewed_sha": marks[-1][1] if marks else None,
        "last_number": last_number(s["bodies"]),
        "files": s["files"],
    }, indent=1))


def parse_lines(raw):
    m = re.match(r"^(\d+)(?:-(\d+))?$", raw or "")
    if not m:
        raise Fail(2, f"--line must be N or N-M, got {raw!r}")
    start = int(m.group(1))
    end = int(m.group(2) or start)
    if end < start:
        raise Fail(2, f"--line range {raw} runs backwards")
    return start, end


def read_body(args):
    if not args.body_file:
        raise Fail(2, f"{args.command} needs --body-file")
    try:
        with open(args.body_file, encoding="utf-8") as fh:
            body = fh.read().strip()
    except OSError as e:
        raise Fail(2, f"can't read --body-file: {e}")
    if not body:
        raise Fail(2, "--body-file is empty")
    return body


def open_state(c, args):
    ctx = c.state()
    if ctx["state"] in ("closed", "merged") and not args.allow_closed:
        raise Fail(4, f"{ctx['ref']} is {ctx['state']}; nothing written. "
                      f"Pass --allow-closed only if the user asked to "
                      f"{args.command} on it anyway")
    return ctx


def read_batch(path):
    try:
        with open(path, encoding="utf-8") as fh:
            entries = json.load(fh)
    except (OSError, ValueError) as e:
        raise Fail(2, f"can't read --batch: {e}")
    if not isinstance(entries, list) or not entries:
        raise Fail(2, "--batch must be a non-empty JSON list")
    out = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not e.get("body_file"):
            raise Fail(2, f"--batch entry {i} needs body_file")
        if bool(e.get("path")) != bool(e.get("line")):
            raise Fail(2, f"--batch entry {i}: path and line go together")
        if e.get("line"):
            parse_lines(str(e["line"]))
        out.append(argparse.Namespace(command="post", body_file=e["body_file"],
                                      path=e.get("path"), line=e.get("line") and str(e["line"]),
                                      removed=bool(e.get("removed"))))
    return out


def cmd_post(args):
    if args.batch:
        if args.path or args.line or args.body_file:
            raise Fail(2, "--batch replaces --body-file, --path, and --line")
        entries = read_batch(args.batch)
    elif args.approve:
        raise Fail(2, "--approve works with --batch only")
    else:
        if bool(args.path) != bool(args.line):
            raise Fail(2, "--path and --line go together; leave both out for a general comment")
        entries = [args]
    if args.approve and not args.head:
        raise Fail(2, "--approve needs --head, so the approval is pinned to the reviewed head")
    bodies = [read_body(e) for e in entries]
    for i, (e, b) in enumerate(zip(entries, bodies)):
        if args.batch and e.path and re.match(r"\*\*\d+\. nitpick\b", b):
            raise Fail(2, f"--batch entry {i} is a nitpick with a path: "
                          f"nitpicks go in the summary, not inline")

    c, _ = client(args)
    ctx = open_state(c, args)
    head = ctx["head_sha"]
    if args.head and not head.startswith(args.head):
        raise Fail(3, f"{ctx['ref']} head is {head[:12]}, not {args.head[:12]}; "
                      "re-review the new head before posting")
    if args.approve and c.is_author(ctx):
        raise Fail(8, f"{ctx['ref']} is your own; you can't approve it. Nothing posted")
    seen = {}
    plans = [plan(c, seen, e, f"{MARKER.format(head)}\n{norm(b)}") for e, b in zip(entries, bodies)]
    if args.batch:
        wrote = post_batch(c, ctx, entries, plans, args.dry_run, args.approve)
    else:
        out = post_one(c, ctx, plans[0], args.dry_run)
        wrote = out["posted"] in ("inline", "general")
        print(json.dumps(out, indent=1 if args.dry_run else None))
    if args.approve and args.dry_run:
        print(json.dumps({"approved": "dry-run"}))
    elif args.approve:
        try:
            c.approve(ctx)
        except Fail as e:  # the comments landed; say the approval didn't
            print(json.dumps({"approved": "failed", "reason": str(e)}))
        else:
            print(json.dumps({"approved": True}))
    if wrote:
        try:
            added = c.add_reviewer()
        except (Fail, AttributeError, KeyError, TypeError, ValueError) as e:  # the comments landed; don't fail the run over the sidebar
            print(json.dumps({"reviewer": "failed", "reason": str(e)}))
        else:
            if added:
                print(json.dumps({"reviewer": added}))


def plan(c, seen, e, body):
    """Where one comment would land, without posting. `seen` caches the diff and existing comments."""
    kind, reason, anchor = "general", None, None
    if e.path:
        start, end = parse_lines(e.line)
        if "files" not in seen:
            seen["files"] = c.files()
        f = seen["files"].get(e.path)
        removed = e.removed
        rows = f and (f["removed"] if removed else f["lines"])
        if f is None:
            reason = f"{e.path} is not in the diff"
        elif end not in rows:
            reason = (f"{e.path}:{end} is not a deleted line" if removed
                      else f"{e.path}:{end} is outside the diff hunks")
        else:
            if start != end and not all(n in rows for n in range(start, end + 1)):
                start = end
            kind = "inline"
            anchor = (start, end, {"old_path": f["old_path"], "removed": removed,
                                   "old_line": None if removed else f["lines"][end]})
    key = (e.path, anchor[1], same(body)) if kind == "inline" else (None, None, same(body))
    if "existing" not in seen:
        seen["existing"] = c.existing()
    if key in seen["existing"]:
        kind, reason = "skipped", "same comment already on the PR"
    seen["existing"].add(key)
    return {"kind": kind, "reason": reason, "anchor": anchor, "path": e.path, "body": body}


def dry(p, kind):
    return {"posted": f"dry-run:{kind}", "reason": p["reason"], "id": None, "path": p["path"],
            "line": p["anchor"][1] if p["anchor"] else None, "body": p["body"]}


def post_one(c, ctx, p, dry_run):
    if p["kind"] == "skipped":
        return {"posted": "skipped", "reason": p["reason"], "id": None}
    if dry_run:
        return dry(p, p["kind"])
    if p["kind"] == "inline":
        start, end, old = p["anchor"]
        nid = c.post_inline(ctx, p["path"], start, end, p["body"], old)
    else:
        nid = c.post_general(ctx, p["body"])
    return {"posted": p["kind"], "reason": p["reason"], "id": nid}


def post_batch(c, ctx, entries, plans, dry_run, approve=False):
    """Inline comments go out as one review; the rest as general comments, a pause apart.
    On GitHub an approval is always a review, even with no inline comments."""
    def emit(i, out):
        print(json.dumps({"index": i, **out}))

    inline = [i for i, p in enumerate(plans) if p["kind"] == "inline"]
    no_path = [i for i, e in enumerate(entries) if not e.path]
    summary = no_path[-1] if no_path and plans[no_path[-1]]["kind"] == "general" else None
    review = bool(inline) or (approve and c.SUMMARY == "review")
    in_review = summary if review and c.SUMMARY == "review" else None
    general = [i for i, p in enumerate(plans) if p["kind"] == "general" and i not in (summary, in_review)]
    if summary is not None and summary != in_review:
        general.append(summary)

    for i, p in enumerate(plans):
        if p["kind"] == "skipped":
            emit(i, {"posted": "skipped", "reason": p["reason"], "id": None})
    if dry_run:
        for i in inline:
            emit(i, dry(plans[i], "inline"))
        if in_review is not None:
            emit(in_review, dry(plans[in_review], "review"))
        for i in general:
            emit(i, dry(plans[i], "general"))
        return False

    links = {}

    def remember(i, nid, is_general):
        n = item_number(plans[i]["body"])
        url = n and nid and ctx.get("web_url") and c.link(ctx, nid, is_general)
        if url:
            links[n] = url

    def linked(body):
        new = link_verdict(body, links)
        return new, len(set(re.findall(r"\[(\d+)\]\(", new)) - set(re.findall(r"\[(\d+)\]\(", body)))

    wrote = False
    rid = None
    if review:
        rid, ids = c.post_review(ctx, [plans[i] for i in inline],
                                 plans[in_review]["body"] if in_review is not None else None,
                                 "APPROVE" if approve else "COMMENT")
        for i, nid in zip(inline, ids):
            emit(i, {"posted": "inline", "reason": None, "id": nid})
            remember(i, nid, False)
        if in_review is not None:
            emit(in_review, {"posted": "review", "reason": None, "id": rid})
        wrote = True
    for i in general:
        if wrote:
            time.sleep(WRITE_PAUSE)
        body, count = linked(plans[i]["body"]) if i == summary else (plans[i]["body"], 0)
        nid = c.post_general(ctx, body)
        emit(i, {"posted": "general", "reason": plans[i]["reason"], "id": nid})
        if count:
            print(json.dumps({"linked": count}))
        if i != summary:
            remember(i, nid, True)
        wrote = True
    if in_review is not None and links:
        # The review's comment ids only exist once it's posted, so link the verdict by editing it.
        body, count = linked(plans[in_review]["body"])
        if count:
            try:
                c.edit_review(rid, body)
            except Fail as e:  # the review landed; say the links didn't
                print(json.dumps({"linked": "failed", "reason": str(e)}))
            else:
                print(json.dumps({"linked": count}))
    return wrote


def cmd_followup(args):
    cmd = args.command
    if not args.comment:
        raise Fail(2, f"{cmd} needs --comment")
    if args.review and args.general:
        raise Fail(2, "--review and --general are exclusive: pass the one post printed")
    if args.review and cmd != "edit":
        raise Fail(2, "--review works with edit only: a submitted review can't be deleted, "
                      "replied to, or resolved")
    body = read_body(args) if cmd in ("edit", "reply") else None

    c, provider = client(args)
    if args.general and cmd in ("reply", "resolve") and provider == "github":
        raise Fail(2, f"a GitHub general comment has no thread to {cmd}; edit it instead")
    if cmd != "resolve":
        open_state(c, args)
    if args.dry_run:
        print(json.dumps({cmd: "dry-run", "id": args.comment, "body": body}, indent=1))
        return

    if cmd == "edit" and args.review:
        if not hasattr(c, "edit_review"):
            raise Fail(2, "--review is GitHub only; a GitLab summary is a general comment")
        nid = c.edit_review(args.comment, body)
    elif cmd == "edit":
        nid = c.edit(args.comment, body, args.general)
    elif cmd == "delete":
        nid = c.delete(args.comment, args.general)
    elif cmd == "reply":
        nid = c.reply(args.comment, body, args.general)
    else:
        nid = c.resolve(args.comment, args.general)
    print(json.dumps({cmd: True, "id": nid}))


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    p = argparse.ArgumentParser(prog="pr.py", add_help=False)
    p.add_argument("command", choices=["state", "post", "edit", "delete", "reply", "resolve"])
    p.add_argument("pr")
    p.add_argument("--provider", choices=["github", "gitlab"])
    p.add_argument("--repo", help="owner/name or group/sub/project")
    p.add_argument("--host", help="GitHub Enterprise or self-hosted GitLab host")
    p.add_argument("--body-file")
    p.add_argument("--path")
    p.add_argument("--line")
    p.add_argument("--removed", action="store_true")
    p.add_argument("--head")
    p.add_argument("--comment")
    p.add_argument("--general", action="store_true")
    p.add_argument("--allow-closed", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--batch")
    p.add_argument("--review", action="store_true")
    p.add_argument("--approve", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if args.command == "state":
            cmd_state(args)
        elif args.command == "post":
            cmd_post(args)
        else:
            cmd_followup(args)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
