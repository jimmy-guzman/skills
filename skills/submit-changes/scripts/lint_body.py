#!/usr/bin/env python3
"""Lint a drafted PR or MR body before it is shown to the user.

Stdlib only.
"""

import re
import subprocess
import sys

USAGE = """\
Usage:
  lint_body.py BODY.md [--files CHANGED.txt | --base REF] [--title TITLE] [--template]

Prints one line per problem: BODY.md:LINE: message
A warning is prefixed "warning: "; it asks a question, it does not fail.
CHANGED.txt holds one changed path per line (git diff --name-only).
--base REF lists them itself with git diff --name-only REF...HEAD.
--title TITLE also checks the PR title; its problems print as BODY.md:title.
--template says the body follows the repo's PR template: no default-shape checks.

Errors, anywhere:
  em dash, en dash, middle dot, curly quotes or apostrophes
  arrows or box corners in a plain fence: mermaid for a flow, console for command output
Errors outside fenced code blocks:
  assertions without evidence ("tests pass", "tested locally", ...)
  self-grading words ("robust", "comprehensive", "properly", ...)
Errors when the body uses the default shape (a "### Why", "### What",
"### How" or "### Review" heading) and --template is not passed:
  a run-in label such as **Why.** in place of a heading
  a section heading with nothing under it, or one that appears twice
  Why or What first, Review last
  a ticket line above the first section: it goes under the heading
  Why opening with "This PR", "This change", "Adds", and the like
Errors with --files or --base:
  a backticked path that is not in the diff
  a claim of a new or added test when no test file changed
Warnings:
  bullets at any indent: 3+ version arrows (->), more than one semicolon
  in the default shape, 4+ bullets or How paragraphs that each lead with a file path
  title, after its ticket or type prefix: "and", a how or condition clause
  ("with", "by", "via", "using", "when", "if", "unless"), more than 50 characters

Exit codes:
  0 clean, or warnings only
  1 errors found; fix every error before showing the body
  2 bad arguments, unreadable file, or failed git diff
"""

CHARS = {
    "—": "em dash: replace with period, comma, or hyphen",
    "–": "en dash: replace with period, comma, or hyphen",
    "·": "middle dot: replace with period, comma, or hyphen",
    "“": "curly quote: replace with straight quote",
    "”": "curly quote: replace with straight quote",
    "‘": "curly apostrophe: replace with straight apostrophe",
    "’": "curly apostrophe: replace with straight apostrophe",
}
BULLET = re.compile(r"^( *)- (.*)")
CODE = re.compile(r"`([^`]+)`")
LABEL = re.compile(r"^\*\*([A-Za-z]+)\.\*\*")
HEADING = re.compile(r"^### (Why|What|How|Review)$")
OPENING = ("Why", "What")
TICKET = re.compile(
    r"^(?:(?i:closes|fixes|resolves|relates to)\s+)?"
    r"(?:#\d+|[A-Z][A-Z0-9]+-\d+|\[[A-Z][A-Z0-9]+-\d+\]\([^)]+\))\.?$"
)
OPENERS = re.compile(
    r"^(?:this (?:pr|mr|change|commit|patch)\b|introduc(?:es|ing)\b|adds?\b"
    r"|updates?\b|implements?\b|refactors?\b)",
    re.IGNORECASE,
)
ASSERTIONS = re.compile(
    r"\b(?:(?:all )?tests (?:pass|are passing|passed)|tested locally"
    r"|verified locally|manually tested|fully backwards? compatible"
    r"|backwards? compatible|works as expected|no regressions?|should work)\b",
    re.IGNORECASE,
)
SELF_GRADING = re.compile(
    r"\b(comprehensive(?:ly)?|robust(?:ly)?|seamless(?:ly)?|properly|correctly"
    r"|enhanc(?:e|es|ed|ing)|leverag(?:e|es|ed|ing)|streamlin(?:e|es|ed|ing))\b",
    re.IGNORECASE,
)
# "`pnpm dev` was not run" offers a manual check as the missing proof. The fix
# is a test, not a manual run. A behavior no test can reach ("the retry path
# never ran against the real API") passes.
SKIPPED_STEP = re.compile(
    r"`[^`]+`\s+(?:was|were|has|have|is)?\s*(?:not|n't|never)\s+(?:been\s+)?(?:run|tested|executed)\b"
    r"|\b(?:wasn't|weren't|was not|were not|not|never|didn't)\s+(?:been\s+)?(?:run|ran|tested|tried|verified|checked)\s+"
    r"(?:in|on|against|with|via)?\s*(?:the\s+)?(?:dev|development|staging|prod|production|locally|local|ci|a browser|the browser)\b"
    r"|\b(?:untested|not tested)\s+(?:in|on)\s+(?:dev|staging|prod|production|ci)\b",
    re.IGNORECASE,
)
TEST_CLAIM = re.compile(
    r"\b(?:adds?|added|new|wrote|writes?|introduc(?:es|ed))\b[^.;]{0,30}?"
    r"\b(?:unit |integration |e2e |snapshot |regression )?tests?\b",
    re.IGNORECASE,
)
TEST_FILE = re.compile(r"(?:^|/)(?:tests?|__tests__|spec)/|[._-](?:test|spec)\.|_test\.")
EXTENSIONS = {
    "ts", "tsx", "js", "jsx", "mjs", "cjs", "vue", "svelte", "astro", "css", "scss",
    "less", "html", "md", "mdx", "json", "yaml", "yml", "toml", "ini", "env", "txt",
    "rs", "py", "go", "java", "kt", "kts", "rb", "php", "cs", "swift", "c", "h",
    "cpp", "hpp", "sh", "bash", "zsh", "sql", "graphql", "gql", "prisma", "proto",
    "lock", "sum", "mod", "xml", "csv", "dockerfile", "tf", "hcl",
}
PATH = re.compile(r"^(?:[\w.-]+/)*[\w.-]+\.([A-Za-z]\w{0,10})$")
LEAD = re.compile(r"^`([^`]+)`")
PLAIN_FENCES = {"", "text", "txt", "plain", "plaintext"}
DRAWING = re.compile(r"->|→|[┌┐┘]")
MAX_PATH_LED = 3
TITLE_PREFIX = re.compile(
    r"^(?:Draft:\s*)?(?:\[?[A-Z][A-Z0-9]+-\d+\]?:?\s*)?(?:\w+(?:\([^)]*\))?!?:\s*)?[^\w`]*"
)
TITLE_CLAUSE = re.compile(r"\b(and|with|by|via|using|when|if|unless)\b", re.IGNORECASE)
MAX_TITLE = 50


def lint_title(title):
    """Warnings only: a long title is sometimes right, so it asks, never fails."""
    desc = TITLE_PREFIX.sub("", title.strip(), count=1)
    bare = CODE.sub("", desc)
    out = []
    words = {m.group(1).lower() for m in TITLE_CLAUSE.finditer(bare)}
    if "and" in words:
        out.append('warning: "and" in the title: one change, or two PRs?')
    clause = sorted(words - {"and"})
    if clause:
        out.append(f'warning: "{clause[0]}" in the title: how or when belongs in the body; say what changed for the reader')
    if len(desc) > MAX_TITLE:
        out.append(f"warning: title runs {len(desc)} characters after its prefix: what is the one thing that changed?")
    return out


def path_like(token):
    if token.startswith("@") or "://" in token or " " in token or "<" in token:
        return False
    m = PATH.match(token)
    return bool(m) and m.group(1).lower() in EXTENSIONS


def in_diff(token, files):
    if token in files:
        return True
    base = token.rsplit("/", 1)[-1]
    return any(f == token or f.endswith("/" + token) or f.rsplit("/", 1)[-1] == base for f in files)


def lint(lines, files=None, template=False):
    problems = []

    def warn(n, message):
        problems.append((n, "warning: " + message))

    fenced = False
    plain_fence = False  # an unlabelled or text fence, where a drawing doesn't belong
    drawn = False  # this plain fence was already flagged
    label = None  # (name, heading line)
    seen = []  # sections in order, with their line numbers
    filled = set()  # sections with something under the heading
    path_led = []  # bullets and How paragraphs that lead with a file path
    preceded = False  # text appeared before the first section
    ticket_above = None  # line of a ticket reference above every heading
    review_para = False  # inside the Review paragraph itself
    review_done = False  # the Review paragraph has ended
    review_end = None  # line of the first text after the Review paragraph
    test_claims = []
    run_in = []  # an error only beside ### headings: a repo's docs may prescribe them

    for n, line in enumerate(lines, 1):
        for ch, message in CHARS.items():
            if ch in line:
                problems.append((n, message))
        if line.lstrip().startswith("```"):
            fenced = not fenced
            plain_fence = fenced and line.strip().strip("`").strip().lower() in PLAIN_FENCES
            drawn = False
            if label:
                filled.add(label[0])
            continue
        if fenced:
            if plain_fence and not drawn and DRAWING.search(line):
                drawn = True
                problems.append((n, "arrows or boxes in a plain fence: draw a flow as a ```mermaid block; fence command output as ```console"))
            continue
        stripped = line.strip()
        if not stripped:
            if review_para:
                review_para, review_done = False, True
            continue
        if review_done and review_end is None:
            review_end = n

        h = not template and HEADING.match(stripped)
        if h:
            name = h.group(1)
            if name in dict(seen):
                problems.append((n, f"### {name} appears twice: merge the sections"))
            first = not seen
            seen.append((name, n))
            label = (name, n)
            if first and name not in OPENING:
                problems.append((n, f"### {name} comes after ### Why or ### What: open with one of them"))
            if first and preceded:
                problems.append((n, f"nothing goes above ### {name}: the body opens with its first section"))
            if first and ticket_above:
                problems.append((ticket_above, f"ticket line above ### {name}: move it under the heading, as its first line"))
            preceded = True
            continue
        if line.startswith(("## ", "### ")):
            label = None
            preceded = True
            continue
        m = LABEL.match(stripped)
        if m:
            run_in.append((n, f"run-in label **{m.group(1)}.**: use a ### heading"))
        if TICKET.match(stripped):
            if not seen and ticket_above is None:
                ticket_above = n
            if label and label == (seen[0][0], seen[0][1]) and label[0] not in filled:
                continue  # the first section's first line may be the ticket; its point follows
        elif not seen:
            preceded = True
        if label and label[0] not in filled:
            filled.add(label[0])
            if label[0] == "Why" and OPENERS.match(stripped):
                problems.append((n, "Why opens with the change, not the problem: start with what was wrong"))
            if label[0] == "Review":
                review_para = True

        for am in ASSERTIONS.finditer(stripped):
            problems.append((n, f'assertion without evidence "{am.group(0)}": show the before and after, or cut'))
        for km in SKIPPED_STEP.finditer(stripped):
            problems.append((n, f'manual check "{km.group(0)}": write a test for the behavior, or name what no test can reach'))
        for sm in SELF_GRADING.finditer(stripped):
            problems.append((n, f'self-grading word "{sm.group(1)}": cut it or say what it means'))
        if files is not None:
            for token in CODE.findall(stripped):
                if path_like(token) and not in_diff(token, files):
                    problems.append((n, f"`{token}` is not in the diff: fix the name or drop the claim"))
            if TEST_CLAIM.search(stripped):
                test_claims.append(n)

        b = BULLET.match(line)
        if b:
            text = b.group(2)
            lead = LEAD.match(text)
            if lead and path_like(lead.group(1)):
                path_led.append(n)
            if text.count("->") >= 3:
                warn(n, "3+ version arrows on one bullet: would a sub-list read better?")
            if text.count(";") > 1:
                warn(n, "more than one semicolon in a bullet: two bullets, or one clause fewer?")
        elif label and label[0] == "How" and lines[n - 2].strip() in ("", "### How"):
            lead = LEAD.match(stripped)
            if lead and path_like(lead.group(1)):
                path_led.append(n)

    if not seen:
        return sorted(problems)

    problems += run_in
    for name, at in seen:
        if name not in filled:
            problems.append((at, f"### {name} has nothing under it: write it or drop the heading"))
    if not any(name in OPENING for name, _ in seen):
        problems.append((seen[0][1], "no ### Why or ### What section: the body opens with the problem or the change"))
    if "Review" in dict(seen) and review_end is not None:
        problems.append((review_end, "text after ### Review: the Review paragraph closes the body"))
    if len(path_led) > MAX_PATH_LED:
        warn(path_led[0], f"{len(path_led)} bullets or How paragraphs each lead with a file path: is this a file inventory? group by change")
    if files is not None and test_claims and not any(TEST_FILE.search(f) for f in files):
        for n in test_claims:
            problems.append((n, "claims a test change, but no test file is in the diff"))
    return sorted(problems)


def read_lines(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().splitlines()


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if argv else 2
    path, opts = argv[0], {}
    rest = argv[1:]
    while rest:
        if rest[0] == "--template" and rest[0] not in opts:
            opts[rest[0]] = True
            rest = rest[1:]
            continue
        if len(rest) < 2 or rest[0] not in ("--files", "--base", "--title") or rest[0] in opts:
            print(USAGE)
            return 2
        opts[rest[0]] = rest[1]
        rest = rest[2:]
    if "--files" in opts and "--base" in opts:
        print(USAGE)
        return 2
    files = None
    try:
        lines = read_lines(path)
        if "--files" in opts:
            files = [f.strip() for f in read_lines(opts["--files"]) if f.strip()]
        elif "--base" in opts:
            out = subprocess.run(
                ["git", "diff", "--name-only", f"{opts['--base']}...HEAD"], capture_output=True, text=True, check=True
            ).stdout
            files = [f.strip() for f in out.splitlines() if f.strip()]
    except subprocess.CalledProcessError as e:
        print(f"error: git diff failed: {e.stderr.strip()}", file=sys.stderr)
        return 2
    except (OSError, UnicodeDecodeError) as e:
        print(f"error: can't read: {e}", file=sys.stderr)
        return 2
    problems = lint(lines, files, template="--template" in opts)
    for n, message in problems:
        print(f"{path}:{n}: {message}")
    if "--title" in opts:
        for message in lint_title(opts["--title"]):
            print(f"{path}:title: {message}")
    return 1 if any(not m.startswith("warning: ") for _, m in problems) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
