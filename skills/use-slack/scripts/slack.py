#!/usr/bin/env python3
"""Call any Slack Web API method as the user, via the browser session (d cookie).

Usage:
  slack.py <method> [key=value ...]
  slack.py upload <path> channel=<C or D id> [thread_ts=...] [title=...] [initial_comment=@-]

Env: SLACK_D_COOKIE, SLACK_URL (https://<workspace>.slack.com; any other host but
loopback is refused, so the cookie never leaves Slack).
Optional SLACK_XOXC_TOKEN; without it, or when it has rotated, the token is
fetched from the workspace page using the cookie.
key=@- reads that value from stdin (one key at most), for multi-line text.
Values that look like JSON (arrays, objects) pass through as strings; Slack parses them.
chat.postMessage and chat.update: when text has "• ", "- ", "* ", "1. ", or "1) " lines and no blocks=
is given, text is also sent as a rich_text block so Slack renders a real list.
upload runs files.getUploadURLExternal, POSTs the bytes, then files.completeUploadExternal
(files.upload is retired). Extra key=value pairs go to the completion call.
Prints the JSON response. Exit 1 when Slack returns ok=false.
"""

import http.client
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"
TOKEN_RE = re.compile(r'"api_token":"(xoxc-[^"]+)"')


def slack_host(url):
    """Refuse to send the cookie anywhere but https *.slack.com (or loopback, for tests)."""
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1") and u.scheme in ("http", "https"):
        return url
    if u.scheme == "https" and (host == "slack.com" or host.endswith(".slack.com")):
        return url
    raise SystemExit(f"refusing to send the d cookie to {u.scheme}://{host}: not an https *.slack.com URL")


def fetch_token(base, cookie):
    req = urllib.request.Request(f"{base}/", headers={"Cookie": f"d={cookie}", "User-Agent": UA})
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            resp = e  # Slack serves the signed-in page with a 403; the body still has the token
        with resp:
            html = resp.read()
    # OSError: URLError plus timeouts and resets urlopen doesn't wrap; HTTPException: a cut-off body
    except (OSError, http.client.HTTPException) as e:
        raise SystemExit(f"cannot reach {base}: {getattr(e, 'reason', e)}") from None
    m = TOKEN_RE.search(html.decode("utf-8", "replace"))
    if not m:
        raise SystemExit("no token on the workspace page: the d cookie expired, copy a fresh one")
    return m.group(1)


def post(base, method, params, token, cookie):
    req = urllib.request.Request(
        f"{base}/api/{method}",
        data=urllib.parse.urlencode(params).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Cookie": f"d={cookie}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise SystemExit(f"HTTP {e.code} from {method}") from None
            if attempt == 2:
                raise SystemExit("HTTP 429 three times, giving up") from None
            time.sleep(int(e.headers.get("Retry-After", "5")))
        except (OSError, http.client.HTTPException) as e:
            raise SystemExit(f"cannot reach {base}: {getattr(e, 'reason', e)}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise SystemExit(f"non-JSON response from {method}: {body[:200]!r}") from None


LIST_RE = re.compile(r"(?:([•\-*])|(\d+)[.)])\s+(.*)")
QUOTE_RE = re.compile(r"(?:>|&gt;) ?(.*)")
DATE_RE = re.compile(r"!date\^(\d+)\^([^^]*)(?:\^(.+))?")
INLINE_RE = re.compile(
    r"<([^<>\s][^<>]*)>"  # link, mention, channel, broadcast, date
    r"|`([^`\n]+)`"  # inline code
    r"|(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])"
    r"|(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])"
    r"|(?<![\w~])~(?=\S)([^~\n]+?)(?<=\S)~(?![\w~])"
    r"|:([a-z0-9_+'-]*[a-z][a-z0-9_+'-]*):"  # emoji; a letter keeps 10:30:45 as text
    r"|```([^\n]+?)```"  # a fence pair mid-line; last, since one backtick can't match there
)
STYLES = {3: "bold", 4: "italic", 5: "strike"}


def unescape(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def inline(s, style=None):
    """Slack mrkdwn on one line -> rich_text elements, so a list item keeps its formatting."""
    out = []

    def text(t, extra=None):
        st = {**(style or {}), **(extra or {})}
        if not t:
            return
        if not st and out and out[-1]["type"] == "text" and "style" not in out[-1]:
            out[-1]["text"] += t
        else:
            out.append({"type": "text", "text": t} | ({"style": st} if st else {}))

    pos = 0
    for m in INLINE_RE.finditer(s):
        text(unescape(s[pos:m.start()]))
        pos = m.end()
        if m.group(1):
            target, _, label = m.group(1).partition("|")
            if target.startswith("@"):
                out.append({"type": "user", "user_id": target[1:]})
            elif target.startswith("#"):
                out.append({"type": "channel", "channel_id": target[1:]})
            elif target.startswith("!subteam^"):
                out.append({"type": "usergroup", "usergroup_id": target.removeprefix("!subteam^")})
            elif target in ("!here", "!channel", "!everyone"):
                out.append({"type": "broadcast", "range": target[1:]})
            elif d := DATE_RE.fullmatch(target):
                el = {"type": "date", "timestamp": int(d[1]), "format": d[2]}
                if d[3]:
                    el["url"] = unescape(d[3])
                if label:
                    el["fallback"] = unescape(label)
                out.append(el)
            elif target.startswith("!"):  # no rich_text element for it: keep the label
                text(unescape(label or f"<{target}>"))
            else:
                el = {"type": "link", "url": unescape(target)}
                if label:
                    el["text"] = unescape(label)
                if style:
                    el["style"] = dict(style)
                out.append(el)
        elif code := m.group(2) or m.group(7):
            text(unescape(code), {"code": True})
        elif m.group(6):
            out.append({"type": "emoji", "name": m.group(6)})
        else:
            g = next(i for i in STYLES if m.group(i))
            out.extend(inline(m.group(g), {**(style or {}), STYLES[g]: True}))
    text(unescape(s[pos:]))
    return out


def to_blocks(text):
    """Return a rich_text block when text has list lines, else None.

    Slack draws "• " in text= as a plain character; only a rich_text_list renders as a list.
    """
    parts, para, quote, fence, raw, has_list = [], [], [], None, [], False

    def flush():
        if para:
            if "".join(para).strip():  # a blank line alone must not split a list
                parts.append({"type": "rich_text_section", "elements": inline("\n".join(para))})
            para.clear()
        if quote:
            parts.append({"type": "rich_text_quote", "elements": inline("\n".join(quote))})
            quote.clear()

    lines = text.split("\n")[::-1]  # a stack: text after a closing fence goes back on it
    while lines:
        line = lines.pop()
        if fence is None and line.lstrip().startswith("```"):
            flush()
            fence, raw, body = [], [line], line.lstrip()[3:]
            if not body.strip():
                continue
        elif fence is not None:
            raw.append(line)
            body = line
        if fence is not None:  # text inside the fence on the opening or closing line is code too
            end = body.find("```")
            if end < 0:
                fence.append(body)
                continue
            if body[:end].strip():
                fence.append(body[:end])
            if "".join(fence).strip():
                parts.append({"type": "rich_text_preformatted",
                              "elements": [{"type": "text", "text": unescape("\n".join(fence))}]})
            fence = None
            if rest := body[end + 3:].strip():
                lines.append(rest)
            continue
        if q := QUOTE_RE.fullmatch(line):
            quote.append(q.group(1))
            continue
        m = LIST_RE.fullmatch(line)
        if not m:
            if quote:
                flush()
            para.append(line)
            continue
        has_list = True
        flush()
        style = "bullet" if m.group(1) else "ordered"
        item = {"type": "rich_text_section", "elements": inline(m.group(3))}
        if parts and parts[-1]["type"] == "rich_text_list" and parts[-1]["style"] == style:
            parts[-1]["elements"].append(item)
        else:
            start = int(m.group(2) or 1)  # keep the number typed when a list starts past 1
            parts.append({"type": "rich_text_list", "style": style, "elements": [item]}
                         | ({"offset": start - 1} if start > 1 else {}))
    if fence is not None:  # unclosed fence: keep its lines as text
        para.extend(raw)
    flush()
    parts = [p for p in parts if p["elements"]]
    return [{"type": "rich_text", "elements": parts}] if has_list else None


def call(method, params):
    missing = [v for v in ("SLACK_D_COOKIE", "SLACK_URL") if not os.environ.get(v)]
    if missing:
        raise SystemExit(f"missing env: {', '.join(missing)} (try: zsh -ic '...')")
    base = slack_host(os.environ["SLACK_URL"].rstrip("/"))
    cookie = os.environ["SLACK_D_COOKIE"]
    token = os.environ.get("SLACK_XOXC_TOKEN")
    if token:
        out = post(base, method, params, token, cookie)
        if out.get("error") not in ("invalid_auth", "not_authed"):
            return out
    return post(base, method, params, fetch_token(base, cookie), cookie)


def upload(path, params):
    p = pathlib.Path(path)
    if not p.is_file():
        raise SystemExit(f"no such file: {path}")
    if "channel" not in params:
        raise SystemExit("upload needs channel=<C or D id>")
    data = p.read_bytes()
    got = call("files.getUploadURLExternal", {"filename": p.name, "length": len(data)})
    if not got.get("ok"):
        return got
    req = urllib.request.Request(slack_host(got["upload_url"]), data=data,
                                 headers={"Cookie": f"d={os.environ['SLACK_D_COOKIE']}"})
    try:
        urllib.request.urlopen(req, timeout=120).close()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"upload failed: HTTP {e.code}") from None
    except (OSError, http.client.HTTPException) as e:
        raise SystemExit(f"upload failed: {getattr(e, 'reason', e)}") from None
    title = params.pop("title", p.name)
    params["channel_id"] = params.pop("channel")
    params["files"] = json.dumps([{"id": got["file_id"], "title": title}])
    return call("files.completeUploadExternal", params)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    method, args = argv[0], argv[1:]
    if method == "upload":
        if not args:
            raise SystemExit("usage: slack.py upload <path> channel=<id> [key=value ...]")
        path, args = args[0], args[1:]
    bad = [a for a in args if "=" not in a]
    if bad:
        raise SystemExit(f"expected key=value, got: {' '.join(bad)}")
    params = dict(a.split("=", 1) for a in args)
    stdin_keys = [k for k, v in params.items() if v == "@-"]
    if len(stdin_keys) > 1:
        raise SystemExit("only one key can read stdin (@-)")
    if stdin_keys:
        params[stdin_keys[0]] = sys.stdin.read().removesuffix("\n")
    if method in ("chat.postMessage", "chat.update") and "text" in params and "blocks" not in params:
        blocks = to_blocks(params["text"])
        if blocks:
            params["blocks"] = json.dumps(blocks)
    out = upload(path, params) if method == "upload" else call(method, params)
    json.dump(out, sys.stdout, indent=1)
    print()
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
