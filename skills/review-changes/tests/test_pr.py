"""Tests for scripts/pr.py.

Unit tests cover the diff-hunk parser and target parsing. End-to-end tests
run the script against a fake gh on PATH, so nothing reaches GitHub.

Run from the skill root: python3 -m unittest discover -s tests
"""

import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "pr.py")
spec = importlib.util.spec_from_file_location("pr", SCRIPT)
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

PATCH = "@@ -80,6 +80,7 @@ fn\n ctx80\n ctx81\n-old82\n+new82\n+new83\n ctx84\n ctx85\n\\ No newline at end of file\n"

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
body = sys.stdin.read() if "--input" in a else None
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": a, "body": body}) + "\n")
ep = next(x for x in a if x.startswith("repos/") or x in ("graphql", "user"))
post = "POST" in a
query = next((x for x in a if x.startswith("query=")), "")
if ep == "user" and os.environ.get("FAKE_NO_USER"):
    sys.stderr.write("HTTP 403: Resource not accessible by integration\n")
    sys.exit(1)
elif ep == "user":
    print(json.dumps({"login": "sam" if os.environ.get("FAKE_ME_IS_AUTHOR") else "me"}))
elif "PUT" in a and os.environ.get("FAKE_PUT_FAILS"):
    sys.stderr.write("HTTP 403: Forbidden\n")
    sys.exit(1)
elif ep == "graphql" and os.environ.get("FAKE_NO_GRAPHQL"):
    sys.stderr.write("HTTP 403: GitHub GraphQL is not available\n")
    sys.exit(1)
elif ep == "graphql" and "mutation" in query:
    print(json.dumps({"data": {"resolveReviewThread": {"thread": {"isResolved": True}}}}))
elif ep == "graphql":
    print(json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [{"id": "PRRT_other", "isResolved": True,
                   "comments": {"nodes": [{"databaseId": 5}]}},
                  {"id": "PRRT_991", "isResolved": False,
                   "comments": {"nodes": [{"databaseId": 991}]}}]}}}}}))
elif ep.endswith("/pulls/285"):
    st = os.environ.get("FAKE_STATE", "OPEN")
    print(json.dumps({"state": "open" if st == "OPEN" else "closed",
                      "merged_at": "2026-01-01T00:00:00Z" if st == "MERGED" else None,
                      "draft": False, "head": {"sha": "1a2b3c4d5e6f"}, "base": {"ref": "main"},
                      "title": "Tabs", "body": "Closes #41", "user": {"login": "sam"},
                      "html_url": "https://github.com/o/r/pull/285"}))
elif ep.endswith("/files"):
    print(json.dumps([[{"filename": "src/tabs.ts", "patch": os.environ["FAKE_PATCH"],
                        "additions": 2, "deletions": 1}]]))
elif ep.endswith("/reviews") and post:
    print(json.dumps({"id": 7001}))
elif ep.endswith("/reviews"):
    print(json.dumps([[{"id": 1, "body": "<!-- review-changes: 0f0f0f0 -->\n**4. issue (blocking): Old**",
                        "submitted_at": "2026-02-01T00:00:00Z"}]]))
elif "/reviews/" in ep and ep.endswith("/comments"):
    sent = [json.loads(json.loads(l)["body"]) for l in open(os.environ["FAKE_LOG"])
            if "/reviews" in l and '"POST"' in l]
    made = sent[-1]["comments"] if sent else []
    print(json.dumps([[{"id": 800 + i, "path": c["path"], "body": c["body"]}
                       for i, c in enumerate(made)]]))
elif ep.endswith("/comments") and not post and "/pulls/" in ep:
    print(json.dumps([[{"id": 991, "path": "src/tabs.ts", "line": 83, "user": {"login": "me"},
                        "created_at": "2026-01-01T00:00:00Z",
                        "body": "<!-- review-changes: 1a2b3c4 -->\nsame body"},
                       {"id": 992, "in_reply_to_id": 991, "path": "src/tabs.ts", "line": 83,
                        "body": "a reply"}]
                      + ([{"id": 993, "in_reply_to_id": 990, "path": "src/gone.ts", "line": 4,
                           "body": "reply to a deleted comment"},
                          {"id": 995, "in_reply_to_id": 990, "path": "src/gone.ts", "line": 4,
                           "body": "second reply"},
                          {"id": 994, "subject_type": "file", "path": "src/file.ts", "line": None,
                           "body": "file-level note"}] if os.environ.get("FAKE_EXTRA") else [])]))
elif ep.endswith("/comments") and not post:
    print(json.dumps([[]]))
elif ep.endswith("/reviews/7001") and "PUT" not in a:
    print(json.dumps({"id": 7001, "body": "<!-- review-changes: 0f0f0f0 -->\nold"}))
elif ep.endswith("/comments/991") and "PATCH" not in a:
    print(json.dumps({"id": 991, "body": "<!-- review-changes: 1a2b3c4 -->\nold"}))
elif "DELETE" in a:
    pass
else:
    print(json.dumps({"id": 991}))
'''


FAKE_GLAB = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
body = sys.stdin.read() if "--input" in a else None
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": a, "body": body}) + "\n")
ep = next((x for x in a if x.startswith("projects/") or x == "user"), "")
post = "POST" in a
def log():
    return [json.loads(l) for l in open(os.environ["FAKE_LOG"])]
if ep.endswith("/draft_notes") and post:
    print(json.dumps({"id": 600 + sum(1 for l in log() if l["argv"][-1:] != ["--paginate"]
                                      and "/draft_notes" in " ".join(l["argv"]) and "POST" in l["argv"])}))
elif ep.endswith("/draft_notes"):
    if os.environ.get("FAKE_PENDING_DRAFT"):
        print(json.dumps({"id": 1, "note": "half-written"}))
elif ep.endswith("/approve"):
    if os.environ.get("FAKE_APPROVE_FAILS"):
        sys.stderr.write("409 Conflict\n")
        sys.exit(1)
elif ep.endswith("/bulk_publish"):
    if os.environ.get("FAKE_PUBLISH_FAILS"):
        sys.stderr.write("500 boom\n")
        sys.exit(1)
elif ep.endswith("/discussions"):
    published = any(l["argv"][-1:] != ["--paginate"] and "bulk_publish" in " ".join(l["argv"])
                    for l in log()[:-1])
    if published:
        for l in log():
            if "/draft_notes" in " ".join(l["argv"]) and "POST" in l["argv"] and l["body"]:
                d = json.loads(l["body"])
                print(json.dumps({"id": "disc-" + d["note"][-3:], "notes": [
                    {"id": 5000 + int(d["note"][-3:]), "body": d["note"], "position": d["position"]}]}))
elif ep.endswith("/diffs"):
    print(json.dumps({"new_path": "src/tabs.ts", "old_path": "src/tabs.ts",
                      "diff": os.environ["FAKE_PATCH"]}))
elif ep.endswith("/notes") and post:
    print(json.dumps({"id": 9100}))
elif "DELETE" in a:
    pass
elif ep == "user":
    if not os.environ.get("FAKE_NO_USER"):
        print(json.dumps({"id": 7, "username": "me"}))
elif "PUT" in a and os.environ.get("FAKE_PUT_GARBAGE"):
    print(os.environ["FAKE_PUT_GARBAGE"])
elif "PUT" in a and os.environ.get("FAKE_PUT_FAILS"):
    sys.stderr.write("403 Forbidden\n")
    sys.exit(1)
else:
    reviewers = [5, 7] if os.environ.get("FAKE_ME_IS_REVIEWER") else [5]
    if "PUT" in a and body:
        reviewers = json.loads(body)["reviewer_ids"][:1 if os.environ.get("FAKE_ONE_REVIEWER") else None]
    print(json.dumps({"state": "opened", "sha": "1a2b3c4d5e6f", "target_branch": "main",
                      "title": "Tabs", "description": "",
                      "web_url": "https://gitlab.example.com/g/app/-/merge_requests/482",
                      "author": {"username": "sam", "id": 7 if os.environ.get("FAKE_ME_IS_AUTHOR") else 3},
                      "reviewers": [{"id": r} for r in reviewers],
                      "diff_refs": {"base_sha": "b", "start_sha": "s", "head_sha": "1a2b3c4d5e6f"}}))
'''


LINKS = {"1": "https://h/1", "2": "https://h/2", "4": "https://h/4"}


class LinkVerdict(unittest.TestCase):

    def test_links_numbers_in_parentheses_not_counts(self):
        body = "Change: x.\n\nNot ready: 4 issues (1, 2). 1 question (4). 2 nitpicks (5, 6).\n\nReviewed at 1a2b."
        self.assertEqual(pr.link_verdict(body, LINKS),
                         "Change: x.\n\nNot ready: 4 issues ([1](https://h/1), [2](https://h/2)). "
                         "1 question ([4](https://h/4)). 2 nitpicks (5, 6).\n\nReviewed at 1a2b.")

    def test_post_merge_list_and_range_ends(self):
        self.assertEqual(pr.link_verdict("Post-merge follow-ups: 1-4. 1 nitpick (5).", LINKS),
                         "Post-merge follow-ups: [1](https://h/1)-[4](https://h/4). 1 nitpick (5).")

    def test_only_the_verdict_line(self):
        body = "Change: retries (1, 2) times.\n\nReady once answered: 2, 4. 1 nitpick (1)."
        self.assertEqual(pr.link_verdict(body, LINKS),
                         "Change: retries (1, 2) times.\n\nReady once answered: [2](https://h/2), "
                         "[4](https://h/4). 1 nitpick ([1](https://h/1)).")

    def test_edit_keeps_verdict_links(self):
        old = "<!-- review-changes: 1a2b3c4 -->\nNot ready: 2 issues ([1](https://h/1), [2](https://h/2))."
        self.assertEqual(pr.keep_marker(old, "Not ready: 1 issue (2). (1 downgraded to a nitpick.)"),
                         "<!-- review-changes: 1a2b3c4 -->\nNot ready: 1 issue ([2](https://h/2)). "
                         "([1](https://h/1) downgraded to a nitpick.)")

    def test_relinking_a_linked_verdict_changes_nothing(self):
        url = "https://github.com/o/r/pull/2#discussion_r8"
        body = f"Not ready: 1 issue ([2]({url}))."
        self.assertEqual(pr.link_verdict(body, {"2": url}), body)

    def test_duplicate_check_ignores_links(self):
        self.assertEqual(pr.same("<!-- review-changes: 1a2b3c4 -->\nNot ready: 1 issue ([1](https://h/1))."),
                         "Not ready: 1 issue (1).")


class CommentableLines(unittest.TestCase):
    def test_added_and_context_lines(self):
        lines, removed = pr.commentable_lines(PATCH)
        self.assertEqual(lines, {80: 80, 81: 81, 82: None, 83: None, 84: 83, 85: 84})
        self.assertEqual(removed, {82})

    def test_two_hunks(self):
        patch = "@@ -1,2 +1,2 @@\n a\n-b\n+B\n@@ -10,1 +10,2 @@\n j\n+k\n"
        self.assertEqual(pr.commentable_lines(patch), ({1: 1, 2: None, 10: 10, 11: None}, {2}))

    def test_missing_patch(self):
        self.assertEqual(pr.commentable_lines(None), ({}, set()))

    def test_deleted_lines_are_old_side(self):
        patch = "@@ -1,3 +1,2 @@\n a\n-b\n c\n@@ -10,2 +9,1 @@\n-j\n-k\n+K\n"
        self.assertEqual(pr.commentable_lines(patch)[1], {2, 10, 11})


class Targets(unittest.TestCase):
    def test_refs(self):
        self.assertEqual(pr.parse_target("!482", None, None, None), ("gitlab", None, None, 482))
        self.assertEqual(pr.parse_target("#285", "github", None, None), ("github", None, None, 285))

    def test_urls(self):
        self.assertEqual(pr.parse_target("https://github.com/acme/app/pull/12", None, None, None),
                         ("github", "acme/app", "github.com", 12))
        self.assertEqual(
            pr.parse_target("https://gl.acme.io/grp/sub/app/-/merge_requests/7/diffs", None, None, None),
            ("gitlab", "grp/sub/app", "gl.acme.io", 7))

    def test_bad_target(self):
        with self.assertRaises(pr.Fail) as e:
            pr.parse_target("abc", "github", None, None)
        self.assertEqual(e.exception.code, 2)

    def test_line_spans(self):
        self.assertEqual(pr.parse_lines("88"), (88, 88))
        self.assertEqual(pr.parse_lines("70-74"), (70, 74))
        for bad in ("74-70", "x", ""):
            with self.assertRaises(pr.Fail):
                pr.parse_lines(bad)

    def test_last_reviewed_is_newest_not_alphabetical(self):
        marks = pr.review_marks([
            ("2026-01-02T00:00:00Z", "<!-- review-changes: aaaaaaa -->\nnew"),
            ("2026-01-01T00:00:00Z", "<!-- review-changes: fffffff -->\nold"),
            (None, "no marker"),
        ])
        self.assertEqual(marks[-1][1], "aaaaaaa")

    def test_last_number_reads_awareness_comment(self):
        self.assertEqual(pr.last_number([
            (None, "<!-- review-changes: aaaaaaa -->\n**2. issue (blocking): Fix**"),
            (None, "<!-- review-changes: aaaaaaa -->\n**Not from this PR, for awareness**\n\n**5. issue (non-blocking, pre-existing): Old**"),
            (None, "**9. someone else's list, no marker**"),
        ]), 5)
        self.assertEqual(pr.last_number([]), 0)

    def test_marker_stripped_for_dedupe(self):
        self.assertEqual(pr.norm("<!-- review-changes: abc1234 -->\nbody\n"), "body")


class FakeGh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        gh = os.path.join(bindir, "gh")
        with open(gh, "w") as fh:
            fh.write(FAKE_GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp.name, "log")
        self.env = {**os.environ, "PATH": bindir + os.pathsep + os.environ["PATH"],
                    "REVIEW_PR_WRITE_PAUSE": "0",
                    "FAKE_LOG": self.log, "FAKE_PATCH": PATCH}
        self.body = os.path.join(self.tmp.name, "body.md")
        self.write_body("Fix it")

    def tearDown(self):
        self.tmp.cleanup()

    def write_body(self, text):
        with open(self.body, "w") as fh:
            fh.write(text)

    def run_pr(self, *args, **env):
        p = subprocess.run([sys.executable, "-I", SCRIPT, *args, "--provider", "github"],
                           env={**self.env, **env}, capture_output=True, text=True, cwd=self.tmp.name)
        return p.returncode, json.loads(p.stdout) if p.stdout.strip() else None, p.stderr

    def posted(self):
        with open(self.log) as fh:
            return [json.loads(l) for l in fh if '"POST"' in l]


class EndToEndGitHub(FakeGh):
    def test_state(self):
        code, out, _ = self.run_pr("state", "285")
        self.assertEqual(code, 0)
        self.assertEqual((out["state"], out["head_sha"], out["base_ref"], out["body"]),
                         ("open", "1a2b3c4d5e6f", "main", "Closes #41"))
        self.assertEqual(out["threads"]["open"], 1)
        self.assertTrue(out["reviewed_at_head"])
        # The review body's marker is newer than the inline comment's.
        self.assertEqual(out["last_reviewed_sha"], "0f0f0f0")
        self.assertEqual(out["last_number"], 4)
        # The id is what reply and resolve take: the first comment's id.
        self.assertIn(991, [a["id"] for a in out["threads"]["anchors"]])

    def test_state_without_graphql(self):
        # Some sessions answer every GraphQL call with 403. state must still work,
        # with thread resolution reported as unknown rather than open.
        code, out, err = self.run_pr("state", "285", FAKE_NO_GRAPHQL="1")
        self.assertEqual(code, 0, err)
        self.assertEqual((out["head_sha"], out["base_ref"]), ("1a2b3c4d5e6f", "main"))
        self.assertEqual((out["threads"]["open"], out["threads"]["unknown"]), (0, 1))
        self.assertIsNone(out["threads"]["anchors"][0]["resolved"])

    def test_state_rest_edge_cases(self):
        code, out, err = self.run_pr("state", "285", FAKE_EXTRA="1")
        self.assertEqual(code, 0, err)
        anchors = {a["path"]: a for a in out["threads"]["anchors"]}
        self.assertEqual(sorted(a["path"] for a in out["threads"]["anchors"]),
                         ["src/file.ts", "src/gone.ts", "src/tabs.ts"])
        self.assertFalse(anchors["src/file.ts"]["outdated"])
        # Only the thread the poster started is theirs to resolve.
        self.assertEqual({p: a["mine"] for p, a in anchors.items()},
                         {"src/tabs.ts": True, "src/gone.ts": False, "src/file.ts": False})

    def test_state_mine_unknown_without_user(self):
        # An app or Actions token has no user: state still works, ownership unknown.
        code, out, err = self.run_pr("state", "285", FAKE_EXTRA="1", FAKE_NO_USER="1")
        self.assertEqual(code, 0, err)
        self.assertEqual([a["mine"] for a in out["threads"]["anchors"]], [None, None, None])

    def test_resolve_non_numeric_comment_exits_6(self):
        code, _, err = self.run_pr("resolve", "285", "--comment", "PRRT_991")
        self.assertEqual(code, 6, err)

    def test_merged_state(self):
        _, out, _ = self.run_pr("state", "285", FAKE_STATE="MERGED")
        self.assertEqual(out["state"], "merged")
        self.assertTrue(out["reviewed_at_head"])
        self.assertEqual(out["files"], [{"path": "src/tabs.ts", "additions": 2, "deletions": 1}])

    def test_inline_carries_marker(self):
        code, out, _ = self.run_pr("post", "285", "--head", "1a2b3c4", "--path", "src/tabs.ts",
                                   "--line", "82", "--body-file", self.body)
        self.assertEqual((code, out["posted"]), (0, "inline"))
        sent = json.loads(self.posted()[0]["body"])
        self.assertEqual((sent["line"], sent["side"], sent["commit_id"]), (82, "RIGHT", "1a2b3c4d5e6f"))
        self.assertTrue(sent["body"].startswith("<!-- review-changes: 1a2b3c4d5e6f -->"))

    def test_body_with_own_marker_gets_one(self):
        self.write_body("<!--review-changes: b15ea212241bcf41d73958c9b7613c60a0d659af-->\nFix it")
        self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "82", "--body-file", self.body)
        sent = json.loads(self.posted()[0]["body"])["body"]
        self.assertEqual(sent, "<!-- review-changes: 1a2b3c4d5e6f -->\nFix it")

    def test_range_inside_one_hunk(self):
        self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "81-84", "--body-file", self.body)
        sent = json.loads(self.posted()[0]["body"])
        self.assertEqual((sent["start_line"], sent["line"]), (81, 84))

    def test_removed_posts_on_the_left_side(self):
        code, out, err = self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "82",
                                     "--removed", "--body-file", self.body)
        self.assertEqual((code, out["posted"]), (0, "inline"), err)
        sent = json.loads(self.posted()[0]["body"])
        self.assertEqual((sent["line"], sent["side"]), (82, "LEFT"))

    def test_removed_on_a_kept_line_falls_back_to_general(self):
        code, out, _ = self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "81",
                                   "--removed", "--body-file", self.body)
        self.assertEqual((code, out["posted"]), (0, "general"))
        self.assertIn("not a deleted line", out["reason"])

    def test_line_outside_diff_falls_back_to_general(self):
        code, out, _ = self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "52",
                                   "--body-file", self.body)
        self.assertEqual((code, out["posted"]), (0, "general"))
        self.assertIn("outside the diff", out["reason"])
        self.assertIn("/issues/285/comments", " ".join(self.posted()[0]["argv"]))

    def test_duplicate_is_skipped(self):
        self.write_body("same body")
        code, out, _ = self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "83",
                                   "--body-file", self.body)
        self.assertEqual((code, out["posted"]), (0, "skipped"))
        self.assertEqual(self.posted(), [])

    def test_head_moved_exits_3(self):
        code, _, err = self.run_pr("post", "285", "--head", "deadbeef", "--body-file", self.body)
        self.assertEqual(code, 3)
        self.assertIn("re-review", err)

    def test_merged_exits_4(self):
        code, _, err = self.run_pr("post", "285", "--body-file", self.body, FAKE_STATE="MERGED")
        self.assertEqual(code, 4)
        self.assertEqual(self.posted(), [])
        self.assertIn("--allow-closed", err)

    def test_merged_with_allow_closed_posts_inline(self):
        code, out, _ = self.run_pr("post", "285", "--allow-closed",
                                   "--path", "src/tabs.ts", "--line", "82",
                                   "--body-file", self.body, FAKE_STATE="MERGED")
        self.assertEqual((code, out["posted"]), (0, "inline"))

    def test_merged_with_allow_closed_still_checks_head(self):
        code, _, _ = self.run_pr("post", "285", "--allow-closed",
                                 "--head", "deadbeef",
                                 "--body-file", self.body, FAKE_STATE="MERGED")
        self.assertEqual(code, 3)
        self.assertEqual(self.posted(), [])

    def test_dry_run_posts_nothing(self):
        code, out, _ = self.run_pr("post", "285", "--path", "src/tabs.ts", "--line", "82",
                                   "--body-file", self.body, "--dry-run")
        self.assertEqual((code, out["posted"]), (0, "dry-run:inline"))
        self.assertEqual(self.posted(), [])


    def batch(self, entries):
        path = os.path.join(self.tmp.name, "batch.json")
        bodies = []
        for i, (text, loc) in enumerate(entries):
            f = os.path.join(self.tmp.name, f"b{i}.md")
            with open(f, "w") as fh:
                fh.write(text)
            bodies.append({"body_file": f, **loc})
        with open(path, "w") as fh:
            json.dump(bodies, fh)
        return path

    def run_batch(self, path, *args, **env):
        p = subprocess.run([sys.executable, "-I", SCRIPT, "post", "285", "--batch", path, *args,
                            "--provider", "github"],
                           env={**self.env, **env}, capture_output=True, text=True, cwd=self.tmp.name)
        return p.returncode, [json.loads(l) for l in p.stdout.splitlines() if l.strip()], p.stderr

    def test_batch_posts_inline_general_and_skips_duplicate(self):
        path = self.batch([
            ("finding one", {"path": "src/tabs.ts", "line": "82"}),
            ("same body", {"path": "src/tabs.ts", "line": "83"}),
            ("outside", {"path": "src/tabs.ts", "line": "52"}),
            ("summary", {}),
        ])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4")
        self.assertEqual(code, 0, err)
        by = {o["index"]: o for o in out}
        self.assertEqual([by[i]["posted"] for i in range(4)], ["inline", "skipped", "general", "review"])
        self.assertEqual((by[0]["id"], by[3]["id"]), (800, 7001))
        reviews = [p for p in self.posted() if p["argv"][-3].endswith("/reviews")]
        self.assertEqual(len(reviews), 1)
        sent = json.loads(reviews[0]["body"])
        self.assertEqual((sent["event"], sent["commit_id"]), ("COMMENT", "1a2b3c4d5e6f"))
        self.assertEqual([(c["path"], c["line"]) for c in sent["comments"]], [("src/tabs.ts", 82)])
        self.assertTrue(sent["body"].startswith("<!-- review-changes: 1a2b3c4d5e6f -->\nsummary"))
        self.assertEqual(len(self.posted()), 2)  # the review, plus the outside-diff general comment

    def test_batch_links_verdict_numbers_to_comments(self):
        path = self.batch([
            ("**1. issue (blocking): Clamp**", {"path": "src/tabs.ts", "line": "82"}),
            ("**2. issue (blocking): Outside**", {"path": "src/tabs.ts", "line": "52"}),
            ("Not ready: 2 issues (1, 2). 1 nitpick (3).", {}),
        ])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4")
        self.assertEqual(code, 0, err)
        self.assertEqual(out[-1], {"linked": 2})
        puts = [json.loads(l) for l in open(self.log) if '"PUT"' in l]
        self.assertTrue(puts[0]["argv"][-3].endswith("/reviews/7001"))
        self.assertEqual(json.loads(puts[0]["body"])["body"],
                         "<!-- review-changes: 0f0f0f0 -->\nNot ready: 2 issues ("
                         "[1](https://github.com/o/r/pull/285#discussion_r800), "
                         "[2](https://github.com/o/r/pull/285#issuecomment-991)). 1 nitpick (3).")

    def test_failed_verdict_edit_keeps_exit_0(self):
        path = self.batch([
            ("**1. issue (blocking): Clamp**", {"path": "src/tabs.ts", "line": "82"}),
            ("Not ready: 1 issue (1).", {}),
        ])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4", FAKE_PUT_FAILS="1")
        self.assertEqual(code, 0, err)
        self.assertEqual(out[-1]["linked"], "failed")
        self.assertEqual([o["posted"] for o in out if "index" in o], ["inline", "review"])

    def test_batch_with_no_numbered_findings_edits_nothing(self):
        path = self.batch([("finding one", {"path": "src/tabs.ts", "line": "82"}), ("summary", {})])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4")
        self.assertEqual(code, 0, err)
        self.assertNotIn("linked", out[-1])
        self.assertFalse(any('"PUT"' in l for l in open(self.log)))

    def test_batch_dry_run_posts_nothing(self):
        path = self.batch([("finding one", {"path": "src/tabs.ts", "line": "82"}), ("summary", {})])
        code, out, err = self.run_batch(path, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual([o["posted"] for o in out], ["dry-run:inline", "dry-run:review"])
        self.assertEqual(self.posted(), [])

    def test_edit_review_updates_its_body(self):
        code, out, err = self.run_pr("edit", "285", "--comment", "7001", "--review",
                                     "--body-file", self.body)
        self.assertEqual((code, out["edit"]), (0, True), err)
        puts = [json.loads(l) for l in open(self.log) if '"PUT"' in l]
        self.assertTrue(puts[0]["argv"][-3].endswith("/reviews/7001"))
        self.assertEqual(json.loads(puts[0]["body"]), {"body": "<!-- review-changes: 0f0f0f0 -->\nFix it"})

    def test_review_flag_refuses_delete(self):
        code, _, err = self.run_pr("delete", "285", "--comment", "7001", "--review")
        self.assertEqual(code, 2)
        self.assertIn("can't be deleted", err)

    def test_review_and_general_are_exclusive(self):
        code, _, err = self.run_pr("edit", "285", "--comment", "7001", "--review", "--general",
                                   "--body-file", self.body)
        self.assertEqual(code, 2)
        self.assertIn("exclusive", err)

    def test_batch_head_moved_posts_nothing(self):
        path = self.batch([("a", {}), ("b", {})])
        code, _, _ = self.run_batch(path, "--head", "deadbeef")
        self.assertEqual(code, 3)
        self.assertEqual(self.posted(), [])

    def test_batch_bad_entry_posts_nothing(self):
        path = self.batch([("a", {}), ("b", {"path": "src/tabs.ts"})])
        code, _, err = self.run_batch(path)
        self.assertEqual(code, 2)
        self.assertIn("entry 1", err)
        self.assertFalse(os.path.exists(self.log))  # rejected before any gh call

    def test_batch_inline_nitpick_posts_nothing(self):
        path = self.batch([("**4. nitpick (non-blocking): Rename idx**",
                            {"path": "src/tabs.ts", "line": "82"})])
        code, _, err = self.run_batch(path)
        self.assertEqual(code, 2)
        self.assertIn("nitpick", err)
        self.assertFalse(os.path.exists(self.log))  # rejected before any gh call

    def test_batch_pauses_between_general_comments(self):
        path = self.batch([("outside", {"path": "src/tabs.ts", "line": "52"}), ("summary", {})])
        self.env["REVIEW_PR_WRITE_PAUSE"] = "0.3"
        start = time.monotonic()
        code, out, err = self.run_batch(path)
        self.assertEqual(code, 0, err)
        self.assertEqual([o["posted"] for o in out], ["general", "general"])
        self.assertGreaterEqual(time.monotonic() - start, 0.3)

    def test_batch_review_needs_no_pause(self):
        path = self.batch([
            ("finding one", {"path": "src/tabs.ts", "line": "82"}),
            ("same body", {"path": "src/tabs.ts", "line": "83"}),
            ("summary", {}),
        ])
        self.env["REVIEW_PR_WRITE_PAUSE"] = "0.3"
        start = time.monotonic()
        code, out, err = self.run_batch(path)
        took = time.monotonic() - start
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(o["posted"] for o in out), ["inline", "review", "skipped"])
        self.assertLess(took, 3)  # review + summary are one request: no pause

    def reviews_sent(self):
        return [json.loads(p["body"]) for p in self.posted() if p["argv"][-3].endswith("/reviews")]

    def test_approve_sends_one_approve_review(self):
        path = self.batch([("finding one", {"path": "src/tabs.ts", "line": "82"}), ("summary", {})])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4", "--approve")
        self.assertEqual(code, 0, err)
        self.assertEqual([o.get("posted") for o in out], ["inline", "review", None])
        self.assertEqual(out[-1], {"approved": True})
        self.assertEqual([r["event"] for r in self.reviews_sent()], ["APPROVE"])
        self.assertEqual(len(self.posted()), 1)

    def test_approve_summary_only_is_still_a_review(self):
        path = self.batch([("Ready.", {})])
        code, out, err = self.run_batch(path, "--head", "1a2b3c4", "--approve")
        self.assertEqual((code, out[0]["posted"], out[0]["id"]), (0, "review", 7001), err)
        self.assertEqual([r["event"] for r in self.reviews_sent()], ["APPROVE"])

    def test_approve_needs_head(self):
        code, _, err = self.run_batch(self.batch([("Ready.", {})]), "--approve")
        self.assertEqual(code, 2)
        self.assertIn("--head", err)

    def test_approve_needs_batch(self):
        code, _, err = self.run_pr("post", "285", "--head", "1a2b3c4", "--approve",
                                   "--body-file", self.body)
        self.assertEqual(code, 2)
        self.assertIn("--batch", err)

    def test_approve_own_pr_exits_8_and_posts_nothing(self):
        self.env["FAKE_ME_IS_AUTHOR"] = "1"
        code, _, err = self.run_batch(self.batch([("Ready.", {})]), "--head", "1a2b3c4", "--approve")
        self.assertEqual(code, 8)
        self.assertIn("your own", err)
        self.assertEqual(self.posted(), [])

    def test_approve_dry_run_posts_nothing(self):
        code, out, err = self.run_batch(self.batch([("Ready.", {})]), "--head", "1a2b3c4",
                                        "--approve", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual([o.get("posted") for o in out], ["dry-run:review", None])
        self.assertEqual(out[-1], {"approved": "dry-run"})
        self.assertEqual(self.posted(), [])


class BatchGitLab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        glab = os.path.join(bindir, "glab")
        with open(glab, "w") as fh:
            fh.write(FAKE_GLAB)
        os.chmod(glab, os.stat(glab).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp.name, "log")
        self.env = {**os.environ, "PATH": bindir + os.pathsep + os.environ["PATH"],
                    "REVIEW_PR_WRITE_PAUSE": "0", "FAKE_LOG": self.log, "FAKE_PATCH": PATCH}

    def tearDown(self):
        self.tmp.cleanup()

    def run_batch(self, entries, dry_run=False, approve=False, **env):
        rows = []
        for i, (text, loc) in enumerate(entries):
            f = os.path.join(self.tmp.name, f"b{i}.md")
            with open(f, "w") as fh:
                fh.write(text)
            rows.append({"body_file": f, **loc})
        path = os.path.join(self.tmp.name, "batch.json")
        with open(path, "w") as fh:
            json.dump(rows, fh)
        p = subprocess.run([sys.executable, "-I", SCRIPT, "post", "482", "--batch", path,
                            "--provider", "gitlab"] + (["--dry-run"] if dry_run else [])
                           + (["--head", "1a2b3c4", "--approve"] if approve else []),
                           env={**self.env, **env}, capture_output=True, text=True, cwd=self.tmp.name)
        return p.returncode, [json.loads(l) for l in p.stdout.splitlines() if l.strip()], p.stderr

    def writes(self):
        return [json.loads(l) for l in open(self.log)
                if any(m in l for m in ('"POST"', '"DELETE"', '"PUT"'))]

    def test_drafts_then_one_publish_then_summary(self):
        code, out, err = self.run_batch([
            ("finding 001", {"path": "src/tabs.ts", "line": "82"}),
            ("finding 002", {"path": "src/tabs.ts", "line": "84"}),
            ("summary", {}),
        ])
        self.assertEqual(code, 0, err)
        by = {o["index"]: o for o in out if "index" in o}
        self.assertEqual([by[i]["posted"] for i in range(3)], ["inline", "inline", "general"])
        self.assertEqual((by[0]["id"], by[1]["id"]), ("disc-001", "disc-002"))
        kinds = [next(x for x in w["argv"] if x.startswith("projects/")).rsplit("/", 1)[-1]
                 for w in self.writes()]
        self.assertEqual(kinds, ["draft_notes", "draft_notes", "bulk_publish", "notes", "482"])
        self.assertEqual(json.loads(self.writes()[-1]["body"]), {"reviewer_ids": [5, 7]})
        self.assertEqual(out[-1], {"reviewer": "added"})

    def test_summary_posts_with_linked_verdict(self):
        code, out, err = self.run_batch([
            ("**1. issue (blocking): Clamp**\n\nfinding 001", {"path": "src/tabs.ts", "line": "82"}),
            ("Not ready: 1 issue (1).", {}),
        ])
        self.assertEqual(code, 0, err)
        self.assertIn({"linked": 1}, out)
        notes = [w for w in self.writes() if any(x.endswith("/notes") for x in w["argv"])]
        self.assertEqual(json.loads(notes[0]["body"])["body"],
                         "<!-- review-changes: 1a2b3c4d5e6f -->\nNot ready: 1 issue ("
                         "[1](https://gitlab.example.com/g/app/-/merge_requests/482#note_5001)).")

    def test_outside_diff_finding_links_its_general_note(self):
        code, out, err = self.run_batch([
            ("**2. issue (blocking): Outside**", {"path": "src/tabs.ts", "line": "52"}),
            ("Not ready: 1 issue (2).", {}),
        ])
        self.assertEqual(code, 0, err)
        self.assertIn({"linked": 1}, out)
        notes = [w for w in self.writes() if any(x.endswith("/notes") for x in w["argv"])]
        self.assertEqual(json.loads(notes[-1]["body"])["body"],
                         "<!-- review-changes: 1a2b3c4d5e6f -->\nNot ready: 1 issue ("
                         "[2](https://gitlab.example.com/g/app/-/merge_requests/482#note_9100)).")

    def test_own_mr_adds_no_reviewer(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                        FAKE_ME_IS_AUTHOR="1")
        self.assertEqual((code, out[-1]), (0, {"reviewer": "author"}), err)
        self.assertNotIn("PUT", [x for w in self.writes() for x in w["argv"]])

    def test_reviewer_failure_keeps_exit_0(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                        FAKE_PUT_FAILS="1")
        self.assertEqual((code, out[-1]["reviewer"]), (0, "failed"), err)

    def test_unparseable_reviewer_reply_keeps_exit_0(self):
        for env in ({"FAKE_NO_USER": "1"}, {"FAKE_PUT_GARBAGE": "not json"},
                    {"FAKE_PUT_GARBAGE": "[1]"}):
            with self.subTest(env=env):
                open(self.log, "w").close()
                code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                                **env)
                self.assertEqual((code, out[-1]["reviewer"]), (0, "failed"), err)

    def test_all_skipped_retry_leaves_reviewers_alone(self):
        entry = [("finding 001", {"path": "src/tabs.ts", "line": "82"})]
        self.run_batch(entry)
        before = len(self.writes())
        code, out, err = self.run_batch(entry)
        self.assertEqual((code, [o.get("posted") for o in out]), (0, ["skipped"]), err)
        self.assertEqual(len(self.writes()), before)

    def test_one_reviewer_tier_reports_failed(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                        FAKE_ONE_REVIEWER="1")
        self.assertEqual((code, out[-1]["reviewer"]), (0, "failed"), err)

    def test_already_reviewer_sends_no_put(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                        FAKE_ME_IS_REVIEWER="1")
        self.assertEqual((code, out[-1]), (0, {"reviewer": "already"}), err)
        self.assertNotIn("PUT", [x for w in self.writes() for x in w["argv"]])

    def test_dry_run_leaves_reviewers_alone(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                        dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertNotIn("reviewer", out[-1])
        self.assertFalse(any("user" in json.loads(l)["argv"] for l in open(self.log)))
        self.assertEqual(self.writes(), [])

    def test_single_post_adds_reviewer(self):
        f = os.path.join(self.tmp.name, "b.md")
        with open(f, "w") as fh:
            fh.write("finding 001")
        p = subprocess.run([sys.executable, "-I", SCRIPT, "post", "482", "--body-file", f,
                            "--provider", "gitlab"],
                           env=self.env, capture_output=True, text=True, cwd=self.tmp.name)
        out = [json.loads(l) for l in p.stdout.splitlines() if l.strip()]
        self.assertEqual((p.returncode, out[-1]), (0, {"reviewer": "added"}), p.stderr)

    def test_removed_draft_anchors_on_old_line(self):
        code, out, err = self.run_batch([
            ("finding 001", {"path": "src/tabs.ts", "line": "82", "removed": True}),
        ])
        self.assertEqual((code, out[0]["posted"], out[0]["id"]), (0, "inline", "disc-001"), err)
        pos = json.loads(self.writes()[0]["body"])["position"]
        self.assertEqual((pos["old_line"], "new_line" in pos), (82, False))

    def test_pending_drafts_refuse_with_exit_7(self):
        code, _, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                      FAKE_PENDING_DRAFT="1")
        self.assertEqual(code, 7)
        self.assertIn("unpublished draft notes", err)
        self.assertEqual(self.writes(), [])

    def test_approve_after_publish_pinned_to_head(self):
        code, out, err = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"}),
                                         ("summary", {})], approve=True)
        self.assertEqual(code, 0, err)
        kinds = [next(x for x in w["argv"] if x.startswith("projects/")).rsplit("/", 1)[-1]
                 for w in self.writes()]
        self.assertEqual(kinds, ["draft_notes", "bulk_publish", "notes", "approve", "482"])
        approve = self.writes()[kinds.index("approve")]
        self.assertEqual(json.loads(approve["body"]), {"sha": "1a2b3c4d5e6f"})
        self.assertIn({"approved": True}, out)

    def test_approve_own_mr_exits_8(self):
        code, _, err = self.run_batch([("Ready.", {})], approve=True, FAKE_ME_IS_AUTHOR="1")
        self.assertEqual(code, 8, err)
        self.assertEqual(self.writes(), [])

    def test_failed_approve_keeps_the_comments(self):
        code, out, err = self.run_batch([("Ready.", {})], approve=True, FAKE_APPROVE_FAILS="1")
        self.assertEqual(code, 0, err)
        self.assertEqual(out[0]["posted"], "general")
        self.assertEqual(next(o for o in out if "approved" in o)["approved"], "failed")

    def test_failed_publish_deletes_the_drafts_it_made(self):
        code, _, _ = self.run_batch([("finding 001", {"path": "src/tabs.ts", "line": "82"})],
                                    FAKE_PUBLISH_FAILS="1")
        self.assertEqual(code, 5)
        self.assertIn("DELETE", self.writes()[-1]["argv"])


class FollowUpGitLabGeneral(unittest.TestCase):
    def setUp(self):
        self.c = pr.GitLab(None, None, 482)
        self.c.pages = lambda ep: [{"id": "disc-1", "notes": [{"id": 9001, "resolvable": False}]},
                                   {"id": "disc-2", "notes": [{"id": 9100, "resolvable": True},
                                                              {"id": 9101, "resolvable": True}]}]
        self.calls = []
        self.c.api = lambda *a, body=None: self.calls.append((a, body)) or {"id": 7}

    def test_edit_keeps_marker(self):
        self.c.api = lambda *a, body=None: self.calls.append((a, body)) or {
            "body": "<!-- review-changes: abc1234 -->\nold"}
        self.c.edit("9100", "Fix it", general=True)
        self.assertEqual(self.calls[-1], (("-X", "PUT", f"{self.c.mr}/notes/9100"),
                                          {"body": "<!-- review-changes: abc1234 -->\nFix it"}))

    def test_resolve_general_finds_its_discussion(self):
        self.assertEqual(self.c.resolve("9100", general=True), "disc-2")
        self.assertEqual(self.calls, [(("-X", "PUT", f"{self.c.mr}/discussions/disc-2"),
                                       {"resolved": True})])

    def test_reply_general_posts_to_its_discussion(self):
        self.c.reply("9100", "Fixed", general=True)
        self.assertEqual(self.calls[0][0], ("-X", "POST", f"{self.c.mr}/discussions/disc-2/notes"))

    def test_resolve_unreplied_general_exits_6(self):
        with self.assertRaises(pr.Fail) as e:
            self.c.resolve("9001", general=True)
        self.assertEqual(e.exception.code, 6)
        self.assertEqual(self.calls, [])

    def test_unknown_note_exits_6(self):
        with self.assertRaises(pr.Fail) as e:
            self.c.resolve("404", general=True)
        self.assertEqual(e.exception.code, 6)
        self.assertEqual(self.calls, [])

    def test_cli_resolve_general_on_gitlab(self):
        with mock.patch.object(pr.GitLab, "pages", lambda _, ep: self.c.pages(ep)), \
                mock.patch.object(pr.GitLab, "api", lambda _, *a, **k: self.c.api(*a, **k)), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            code = pr.main(["resolve", "482", "--comment", "9100", "--general",
                            "--provider", "gitlab"])
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[0][0][-1], f"{self.c.mr}/discussions/disc-2")



class StateGitLab(unittest.TestCase):
    def test_anchor_outdated_when_position_head_moved(self):
        # disc1's position was taken at the MR's current sha; disc3's at an
        # older one; disc2 has no diff position at all.
        c = pr.GitLab(None, None, 482)
        c.pages = lambda ep: [] if ep.endswith("/diffs") else [
            {"id": "disc1", "notes": [{"resolvable": True, "body": "a",
                                       "position": {"new_path": "a.ts", "new_line": 1, "head_sha": "cur"}}]},
            {"id": "disc2", "notes": [{"resolvable": True, "body": "b"}]},
            {"id": "disc3", "notes": [{"resolvable": True, "body": "c",
                                       "position": {"new_path": "c.ts", "new_line": 3, "head_sha": "old"}}]},
        ]
        c.api = lambda *a, body=None: {"state": "opened", "sha": "cur", "target_branch": "main",
                                       "title": "t"}
        self.assertEqual([a["outdated"] for a in c.state()["anchors"]], [False, False, True])
        # The id is what reply and resolve take: the discussion id.
        self.assertEqual([a["id"] for a in c.state()["anchors"]], ["disc1", "disc2", "disc3"])

    def test_newest_marker_by_note_time(self):
        c = pr.GitLab(None, None, 482)
        c.pages = lambda ep: [] if ep.endswith("/diffs") else [
            {"id": "d1", "notes": [{"body": "<!-- review-changes: aaaaaaa -->",
                                    "created_at": "2026-03-01T00:00:00Z"}]},
            {"id": "d2", "notes": [{"body": "<!-- review-changes: bbbbbbb -->",
                                    "created_at": "2026-01-01T00:00:00Z"}]},
        ]
        c.api = lambda *a, body=None: {"state": "opened", "sha": "cur", "target_branch": "main",
                                       "title": "t"}
        self.assertEqual(pr.review_marks(c.state()["bodies"])[-1][1], "aaaaaaa")

    def test_mine_compares_first_note_author(self):
        c = pr.GitLab(None, None, 482)
        c.pages = lambda ep: [] if ep.endswith("/diffs") else [
            {"id": "d1", "notes": [{"resolvable": True, "body": "a", "author": {"id": 7}},
                                   {"resolvable": True, "body": "reply", "author": {"id": 3}}]},
            {"id": "d2", "notes": [{"resolvable": True, "body": "b", "author": {"id": 3}}]},
        ]
        mr = {"state": "opened", "sha": "cur", "target_branch": "main", "title": "t"}
        c.api = lambda *a, body=None: {"id": 7} if a == ("user",) else mr
        self.assertEqual([a["mine"] for a in c.state(me=c.me())["anchors"]], [True, False])

        def no_user(*a, body=None):
            if a == ("user",):
                raise pr.Fail(5, "403")
            return mr
        c.api = no_user
        self.assertEqual([a["mine"] for a in c.state(me=c.me())["anchors"]], [None, None])


class FollowUpGitHub(FakeGh):
    def calls(self):
        with open(self.log) as fh:
            return [json.loads(l) for l in fh]

    def writes(self):
        return [c for c in self.calls()
                if {"POST", "PATCH", "DELETE"} & set(c["argv"])
                or any("mutation" in x for x in c["argv"])]

    def test_edit_inline(self):
        code, out, _ = self.run_pr("edit", "285", "--comment", "991", "--body-file", self.body)
        self.assertEqual((code, out), (0, {"edit": True, "id": "991"}))
        (w,) = self.writes()
        self.assertIn("PATCH", w["argv"])
        self.assertIn("repos/{owner}/{repo}/pulls/comments/991", w["argv"])
        # The marker survives the edit, so state still counts the post.
        self.assertEqual(json.loads(w["body"]), {"body": "<!-- review-changes: 1a2b3c4 -->\nFix it"})

    def test_edit_general(self):
        code, _, _ = self.run_pr("edit", "285", "--comment", "991", "--general",
                                 "--body-file", self.body)
        self.assertEqual(code, 0)
        (w,) = self.writes()
        self.assertIn("repos/{owner}/{repo}/issues/comments/991", w["argv"])

    def test_delete(self):
        code, out, _ = self.run_pr("delete", "285", "--comment", "991")
        self.assertEqual((code, out["delete"]), (0, True))
        (w,) = self.writes()
        self.assertIn("DELETE", w["argv"])
        self.assertIsNone(w["body"])

    def test_reply(self):
        code, out, _ = self.run_pr("reply", "285", "--comment", "991", "--body-file", self.body)
        self.assertEqual((code, out["reply"]), (0, True))
        (w,) = self.writes()
        self.assertIn("repos/{owner}/{repo}/pulls/285/comments/991/replies", w["argv"])

    def test_resolve_matches_thread_by_first_comment(self):
        code, out, _ = self.run_pr("resolve", "285", "--comment", "991")
        self.assertEqual((code, out), (0, {"resolve": True, "id": "PRRT_991"}))
        (w,) = self.writes()
        self.assertTrue(any('threadId: "PRRT_991"' in x for x in w["argv"]))

    def test_resolve_unknown_comment_exits_6(self):
        code, _, _ = self.run_pr("resolve", "285", "--comment", "404")
        self.assertEqual(code, 6)
        self.assertEqual(self.writes(), [])

    def test_resolve_works_on_merged(self):
        code, _, _ = self.run_pr("resolve", "285", "--comment", "991", FAKE_STATE="MERGED")
        self.assertEqual(code, 0)

    def test_reply_on_general_is_refused(self):
        code, _, _ = self.run_pr("reply", "285", "--comment", "991", "--general",
                                 "--body-file", self.body)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(self.log))

    def test_merged_edit_exits_4(self):
        code, _, err = self.run_pr("edit", "285", "--comment", "991", "--body-file", self.body,
                                   FAKE_STATE="MERGED")
        self.assertEqual(code, 4)
        self.assertEqual(self.writes(), [])
        self.assertIn("edit on it anyway", err)

    def test_dry_run_writes_nothing(self):
        for args in (("edit", "--body-file", self.body), ("delete",),
                     ("reply", "--body-file", self.body), ("resolve",)):
            code, out, _ = self.run_pr(args[0], "285", "--comment", "991", *args[1:], "--dry-run")
            self.assertEqual((code, out[args[0]]), (0, "dry-run"))
        self.assertEqual(self.writes(), [])

    def test_missing_comment_exits_2(self):
        code, _, err = self.run_pr("delete", "285")
        self.assertEqual(code, 2)
        self.assertIn("--comment", err)


if __name__ == "__main__":
    unittest.main()
