"""Tests for scripts/slack.py.

Run from the skill folder: python3 -m unittest discover -s tests
"""

import http.server
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import typing
import unittest
import urllib.parse

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "slack.py"


def run(*args, url=None, token="xoxc-test", stdin=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SLACK_")}
    env["SLACK_D_COOKIE"] = "xoxd-test"
    env["SLACK_URL"] = url or "http://127.0.0.1:9"
    if token:
        env["SLACK_XOXC_TOKEN"] = token
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                          env=env, input=stdin, capture_output=True, text=True, timeout=30, check=False)


class Always429(http.server.BaseHTTPRequestHandler):
    hits: typing.ClassVar[list[float]] = []

    def do_POST(self):
        type(self).hits.append(time.monotonic())
        self.send_response(429)
        self.send_header("Retry-After", "1")
        self.end_headers()

    def log_message(self, *a):
        pass


class Always500(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.send_response(500)
        self.end_headers()

    def log_message(self, *a):
        pass


class HangUp(http.server.BaseHTTPRequestHandler):
    """Accepts the request and closes without a response."""

    def handle(self):
        self.rfile.readline()

    def log_message(self, *a):
        pass


class ShortBody(http.server.BaseHTTPRequestHandler):
    """Promises 1000 bytes, sends 7, closes: 403 for the workspace page, 200 for the API."""

    def do_GET(self):
        self._short(403)

    def do_POST(self):
        self._short(200)

    def _short(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "1000")
        self.end_headers()
        self.wfile.write(b"partial")
        self.close_connection = True

    def log_message(self, *a):
        pass


class NotJson(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<html>oops</html>")

    def log_message(self, *a):
        pass


class FakeSlack(http.server.BaseHTTPRequestHandler):
    """Workspace page holds xoxc-fresh when the cookie is good; the API accepts only that token."""

    page = '<script>{"api_token":"xoxc-fresh","x":1}</script>'
    seen: typing.ClassVar[list[str]] = []
    forms: typing.ClassVar[list[dict]] = []
    uploads: typing.ClassVar[list[bytes]] = []
    upload_status = 200
    url_error = None
    upload_url = None  # None: this server's own /upload/x

    def do_GET(self):
        body = self.page if self.headers.get("Cookie") == "d=xoxd-test" else "<html>sign in</html>"
        self._send(body, "text/html", status=403)  # real Slack answers the workspace page with 403

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/upload/x":
            type(self).uploads.append(raw)
            if type(self).upload_status == "garbage":  # malformed status line: BadStatusLine
                self.wfile.write(b"garbage\r\n\r\n")
            elif type(self).upload_status is not None:  # None: hang up without answering
                self._send("OK - 1", "text/plain", status=type(self).upload_status)
            return
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        type(self).seen.append(token)
        type(self).forms.append(dict(urllib.parse.parse_qsl(raw.decode())))
        ok = token == "xoxc-fresh"
        out = {"ok": ok} if ok else {"ok": False, "error": "invalid_auth"}
        if ok and self.path == "/api/files.getUploadURLExternal":
            if type(self).url_error:
                out = {"ok": False, "error": type(self).url_error}
            else:
                url = type(self).upload_url or f"http://{self.headers['Host']}/upload/x"
                out |= {"upload_url": url, "file_id": "F1"}
        self._send(json.dumps(out), "application/json")

    def _send(self, body, ctype, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


def serve(handler):
    srv = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


class SlackTest(unittest.TestCase):
    def setUp(self):
        FakeSlack.seen.clear()
        FakeSlack.forms.clear()
        FakeSlack.uploads.clear()
        FakeSlack.upload_status = 200
        FakeSlack.url_error = None
        FakeSlack.upload_url = None
        FakeSlack.page = '<script>{"api_token":"xoxc-fresh","x":1}</script>'

    def _run_fake(self, token, *args, stdin=None):
        srv, url = serve(FakeSlack)
        try:
            return run(*(args or ("auth.test",)), url=url, token=token, stdin=stdin)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_at_dash_reads_value_from_stdin(self):
        r = self._run_fake("xoxc-fresh", "chat.postMessage", "channel=C1", "text=@-",
                           stdin="a 'q' \"q\"\n• <https://x|y>\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(FakeSlack.forms), 1)
        self.assertEqual(FakeSlack.forms[0]["channel"], "C1")
        self.assertEqual(FakeSlack.forms[0]["text"], "a 'q' \"q\"\n• <https://x|y>")

    def _post_blocks(self, text, method="chat.postMessage", *extra):
        r = self._run_fake("xoxc-fresh", method, "channel=C1", "text=@-", *extra, stdin=text)
        self.assertEqual(r.returncode, 0, r.stderr)
        form = FakeSlack.forms[-1]
        self.assertEqual(form["text"], text.removesuffix("\n"))  # text stays as the fallback
        return json.loads(form["blocks"])[0]["elements"] if "blocks" in form else None

    def test_bullet_lines_become_a_rich_text_list(self):
        got = self._post_blocks("intro:\n\n• <https://x|y>: a\n- b\n\nafter\n")
        self.assertEqual(got, [
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "intro:\n"}]},
            {"type": "rich_text_list", "style": "bullet", "elements": [
                {"type": "rich_text_section", "elements": [
                    {"type": "link", "url": "https://x", "text": "y"},
                    {"type": "text", "text": ": a"}]},
                {"type": "rich_text_section", "elements": [{"type": "text", "text": "b"}]}]},
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "\nafter"}]},
        ])

    def test_numbered_lines_become_an_ordered_list(self):
        got = self._post_blocks("1. one\n2) two\n", "chat.update", "ts=1.2", "parse=none")
        self.assertEqual(got, [{"type": "rich_text_list", "style": "ordered", "elements": [
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "one"}]},
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "two"}]}]}])

    def test_numbered_items_split_by_blank_lines_stay_one_list(self):
        got = self._post_blocks("1. a\n   \n2. b\n\n3. c\n")
        self.assertEqual(got, [{"type": "rich_text_list", "style": "ordered", "elements": [
            {"type": "rich_text_section", "elements": [{"type": "text", "text": t}]} for t in "abc"]}])

    def test_numbered_list_keeps_the_typed_start(self):
        got = self._post_blocks("intro\n3. third\n4. fourth\n")
        self.assertEqual(got[1]["offset"], 2)
        self.assertEqual(len(got[1]["elements"]), 2)

    def test_list_items_keep_inline_formatting(self):
        got = self._post_blocks(":wave: hi\n• *bold <https://x|y>* _it_ ~st~ `c d` <@U1> <#C2|gen> <!here> <https://z> a &amp; b at 10:30:45\n")
        self.assertEqual(got[0]["elements"], [{"type": "emoji", "name": "wave"}, {"type": "text", "text": " hi"}])
        self.assertEqual(got[1]["elements"][0]["elements"], [
            {"type": "text", "text": "bold ", "style": {"bold": True}},
            {"type": "link", "url": "https://x", "text": "y", "style": {"bold": True}},
            {"type": "text", "text": " "},
            {"type": "text", "text": "it", "style": {"italic": True}},
            {"type": "text", "text": " "},
            {"type": "text", "text": "st", "style": {"strike": True}},
            {"type": "text", "text": " "},
            {"type": "text", "text": "c d", "style": {"code": True}},
            {"type": "text", "text": " "},
            {"type": "user", "user_id": "U1"},
            {"type": "text", "text": " "},
            {"type": "channel", "channel_id": "C2"},
            {"type": "text", "text": " "},
            {"type": "broadcast", "range": "here"},
            {"type": "text", "text": " "},
            {"type": "link", "url": "https://z"},
            {"type": "text", "text": " a & b at 10:30:45"},
        ])

    def test_fenced_code_stays_preformatted_and_is_never_a_list(self):
        got = self._post_blocks("• a\n```\n- not a list\n<https://x|y>\n```\n")
        self.assertEqual(got[1], {"type": "rich_text_preformatted", "elements": [
            {"type": "text", "text": "- not a list\n<https://x|y>"}]})

    def test_text_on_fence_lines_is_kept(self):
        got = self._post_blocks("• a\n```npm test```\n```code here\nmore```\n")
        self.assertEqual(got[1:], [
            {"type": "rich_text_preformatted", "elements": [{"type": "text", "text": "npm test"}]},
            {"type": "rich_text_preformatted", "elements": [{"type": "text", "text": "code here\nmore"}]}])

    def test_text_after_a_closing_fence_is_not_code(self):
        got = self._post_blocks("• step\n```npm test``` runs tests\n• next\n")
        self.assertEqual(got[1:], [
            {"type": "rich_text_preformatted", "elements": [{"type": "text", "text": "npm test"}]},
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "runs tests"}]},
            {"type": "rich_text_list", "style": "bullet", "elements": [
                {"type": "rich_text_section", "elements": [{"type": "text", "text": "next"}]}]}])

    def test_fence_pair_mid_line_is_inline_code(self):
        got = self._post_blocks("• a\nRun ```npm test``` now\n")
        self.assertEqual(got[1], {"type": "rich_text_section", "elements": [
            {"type": "text", "text": "Run "},
            {"type": "text", "text": "npm test", "style": {"code": True}},
            {"type": "text", "text": " now"}]})

    def test_unclosed_fence_stays_text(self):
        got = self._post_blocks("• a\n```code\nb\n")
        self.assertEqual(got[1], {"type": "rich_text_section", "elements": [{"type": "text", "text": "```code\nb"}]})

    def test_empty_fence_sends_no_code_block(self):
        got = self._post_blocks("• a\n```\n\n   \n```\n")
        self.assertNotIn("rich_text_preformatted", [p["type"] for p in got])

    def test_quote_lines_become_a_quote(self):
        got = self._post_blocks("• a\n> q1\n&gt; q2\nafter\n")
        self.assertEqual(got[1:], [
            {"type": "rich_text_quote", "elements": [{"type": "text", "text": "q1\nq2"}]},
            {"type": "rich_text_section", "elements": [{"type": "text", "text": "after"}]}])

    def test_special_mentions_map_to_their_elements(self):
        got = self._post_blocks("• <!date^1392734382^{date_short}|Feb 18> <!subteam^S1|@t> <!foo|x>"
                                " <!date^5^{date}^https://x?a=1&amp;b=2> <!foo> <!channel>\n")
        self.assertEqual(got[0]["elements"][0]["elements"], [
            {"type": "date", "timestamp": 1392734382, "format": "{date_short}", "fallback": "Feb 18"},
            {"type": "text", "text": " "},
            {"type": "usergroup", "usergroup_id": "S1"},
            {"type": "text", "text": " x "},
            {"type": "date", "timestamp": 5, "format": "{date}", "url": "https://x?a=1&b=2"},
            {"type": "text", "text": " <!foo> "},
            {"type": "broadcast", "range": "channel"},
        ])

    def test_text_without_list_lines_sends_no_blocks(self):
        self.assertIsNone(self._post_blocks("plain *text* with - a dash\n```\n- in a fence\n```\n"))

    def test_caller_blocks_are_left_alone(self):
        r = self._run_fake("xoxc-fresh", "chat.postMessage", "channel=C1", "text=• a", "blocks=[]")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeSlack.forms[-1]["blocks"], "[]")

    def test_other_methods_never_get_blocks(self):
        r = self._run_fake("xoxc-fresh", "chat.postEphemeral", "channel=C1", "user=U1", "text=• a")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("blocks", FakeSlack.forms[-1])

    def test_upload_sends_bytes_and_completes(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d, "notes.txt")
            f.write_bytes(b"hello\x00bytes")
            r = self._run_fake("xoxc-fresh", "upload", str(f), "channel=D1", "thread_ts=1.2",
                               "initial_comment=@-", stdin="see attached\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeSlack.uploads, [b"hello\x00bytes"])
        self.assertEqual(FakeSlack.forms[0], {"filename": "notes.txt", "length": "11"})
        self.assertEqual(FakeSlack.forms[1], {
            "channel_id": "D1", "thread_ts": "1.2", "initial_comment": "see attached",
            "files": json.dumps([{"id": "F1", "title": "notes.txt"}]),
        })

    def test_upload_missing_file_is_one_line(self):
        r = run("upload", "/no/such/file", "channel=C1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no such file", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def _upload(self, *args):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d, "notes.txt")
            f.write_bytes(b"hi")
            return self._run_fake("xoxc-fresh", "upload", str(f), *args)

    def test_upload_without_channel_is_one_line(self):
        r = self._upload()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("upload needs channel", r.stderr)
        self.assertEqual(FakeSlack.forms, [])

    def test_upload_stops_when_url_request_fails(self):
        FakeSlack.url_error = "file_too_large"
        r = self._upload("channel=C1")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("file_too_large", r.stdout)
        self.assertEqual(FakeSlack.uploads, [])
        self.assertEqual(len(FakeSlack.forms), 1)

    def test_upload_post_failure_is_one_line(self):
        FakeSlack.upload_status = 500
        r = self._upload("channel=C1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("upload failed: HTTP 500", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(FakeSlack.forms), 1)  # never reached completeUploadExternal

    def test_upload_dropped_connection_is_one_line(self):
        FakeSlack.upload_status = None
        r = self._upload("channel=C1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("upload failed", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(FakeSlack.forms), 1)

    def test_upload_bad_status_line_is_one_line(self):
        FakeSlack.upload_status = "garbage"
        r = self._upload("channel=C1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("upload failed", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_refuses_non_slack_url(self):
        for url in ("https://evil.example", "https://slack.com.evil.example", "http://acme.slack.com"):
            r = run("auth.test", url=url)
            self.assertNotEqual(r.returncode, 0, url)
            self.assertIn("refusing to send the d cookie", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_refuses_non_slack_upload_url(self):
        FakeSlack.upload_url = "https://evil.example/upload/x"
        r = self._upload("channel=C1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refusing to send the d cookie", r.stderr)
        self.assertEqual(FakeSlack.uploads, [])

    def test_accepts_slack_hosts(self):
        spec = importlib.util.spec_from_file_location("slack", SCRIPT)
        slack = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(slack)
        for url in ("https://acme.slack.com", "https://files.slack.com/upload/v1/x"):
            self.assertEqual(slack.slack_host(url), url)

    def _one_line(self, handler, needle, token="xoxc-test"):
        srv, url = serve(handler)
        try:
            r = run("auth.test", url=url, token=token)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(needle, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_http_error_is_one_line(self):
        self._one_line(Always500, "HTTP 500 from auth.test")

    def test_non_json_is_one_line(self):
        self._one_line(NotJson, "non-JSON response from auth.test")

    def test_dropped_connection_is_one_line(self):
        self._one_line(HangUp, "cannot reach")  # RemoteDisconnected is an OSError, not a URLError
        self._one_line(HangUp, "cannot reach", token=None)  # via fetch_token

    def test_cut_off_body_is_one_line(self):
        self._one_line(ShortBody, "cannot reach")  # IncompleteRead is not an OSError
        self._one_line(ShortBody, "cannot reach", token=None)  # 403 page body read in fetch_token

    def test_unreachable_host_is_one_line(self):
        for token in ("xoxc-test", None):  # None goes via fetch_token
            r = run("auth.test", token=token)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("cannot reach", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_two_stdin_keys_is_a_usage_error(self):
        r = run("chat.postMessage", "text=@-", "blocks=@-")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("only one key can read stdin", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_fetches_token_from_cookie_when_unset(self):
        r = self._run_fake(token=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeSlack.seen, ["xoxc-fresh"])

    def test_refetches_when_set_token_is_stale(self):
        r = self._run_fake(token="xoxc-stale")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeSlack.seen, ["xoxc-stale", "xoxc-fresh"])

    def test_expired_cookie_says_so(self):
        FakeSlack.page = "<html>sign in</html>"
        r = self._run_fake(token=None)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("d cookie expired", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_arg_without_equals_is_a_usage_error(self):
        r = run("conversations.replies", "C0123ABCD")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("expected key=value, got: C0123ABCD", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_gives_up_after_third_429_without_sleeping(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), Always429)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = run("auth.test", url=f"http://127.0.0.1:{srv.server_port}")
            done = time.monotonic()
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(len(Always429.hits), 3)
        self.assertIn("429", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        # Retry-After is 1s, so a sleep after the last 429 would show as >= 1s here.
        self.assertLess(done - Always429.hits[-1], 0.9)


if __name__ == "__main__":
    unittest.main()
