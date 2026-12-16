"""Tests for scripts/lint_body.py.

Run from the skill folder: python3 -m unittest discover -s tests
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
SCRIPT = os.path.join(HERE, "..", "scripts", "lint_body.py")
EXAMPLES = os.path.join(HERE, "..", "references", "voice.md")


def write(text, suffix):
    with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8") as fh:
        fh.write(text)
        return fh.name


def run(text, files=None, title=None, template=False):
    """Returns (exit code, output lines). Warnings keep the "warning: " prefix."""
    paths = [write(text, ".md")]
    args = [sys.executable, "-I", SCRIPT, paths[0]]
    if files is not None:
        paths.append(write("\n".join(files) + "\n", ".txt"))
        args += ["--files", paths[1]]
    if title is not None:
        args += ["--title", title]
    if template:
        args.append("--template")
    try:
        p = subprocess.run(args, capture_output=True, text=True, check=False)
        return p.returncode, p.stdout.splitlines()
    finally:
        for path in paths:
            os.unlink(path)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as fh:
        return fh.read()


def words(n):
    return " ".join(["word"] * n)


def shaped(why="Nothing closed the last tab.", how=None, review=None, ticket=None):
    parts = [f"### Why\n\n{ticket}\n\n{why}" if ticket else f"### Why\n\n{why}"]
    if how is not None:
        parts.append(f"### How\n\n{how}")
    if review is not None:
        parts.append(f"### Review\n\n{review}")
    return "\n\n".join(parts) + "\n"


class Characters(unittest.TestCase):
    def test_flagged_with_line_numbers(self):
        code, out = run("ok\nuse — here\nand “quotes”\nit’s\nmid · dot\n2–3\n")
        self.assertEqual(code, 1)
        joined = "\n".join(out)
        self.assertIn(":2: em dash", joined)
        self.assertIn(":3: curly quote", joined)
        self.assertIn(":4: curly apostrophe", joined)
        self.assertIn(":5: middle dot", joined)
        self.assertIn(":6: en dash", joined)


class Bullets(unittest.TestCase):
    def test_three_version_arrows(self):
        code, out = run("- `eslint`: 8 -> 9 -> 10 -> 10.12\n")
        self.assertEqual(code, 0)
        self.assertIn("warning: 3+ version arrows", out[0])
        code, out = run("- Toolchain:\n  - `eslint`: 8 -> 9 -> 10 -> 10.12\n")
        self.assertEqual(code, 0)
        self.assertIn("warning: 3+ version arrows", out[0])

    def test_prose_commas_pass(self):
        self.assertEqual(run("- `a.ts`: guards empty, null, and missing input\n"), (0, []))

    def test_shared_change_names_a_group(self):
        self.assertEqual(run("- Docs: `a.md`, `b.md`, `c.md`\n"), (0, []))

    def test_file_with_several_changes_nests(self):
        body = (
            "- `image-resize.ts`:\n"
            "  - drag a handle on the right edge to resize; only `width` is saved\n"
            "  - pointer capture stops `DragSelectionView` from also selecting the node\n"
        )
        self.assertEqual(run(body), (0, []))

    def test_semicolons(self):
        self.assertEqual(run("- a; b\n"), (0, []))
        code, out = run("  - a; b; c\n")
        self.assertEqual(code, 0)
        self.assertIn("warning: more than one semicolon", out[0])

    def test_drawing_in_a_plain_fence(self):
        for fence in ("```", "```text", "```txt"):
            for drawing in ("a -> b", "a --> b", "a → b", "┌─┐"):
                code, out = run(f"{fence}\n{drawing}\n{drawing}\n```\n")
                self.assertEqual(code, 1, (fence, drawing))
                self.assertEqual(len(out), 1)
                self.assertIn(":2: arrows or boxes in a plain fence", out[0])

    def test_drawings_allowed_elsewhere(self):
        tree = "```txt\nsrc/\n├── a.ts\n│   └── b.ts\n└── c.ts\n```\n"
        self.assertEqual(run(tree), (0, []))
        self.assertEqual(run("```mermaid\nflowchart LR\n  a --> b\n```\n"), (0, []))
        self.assertEqual(run("```rust\nfn f() -> u8 { 1 }\n```\n"), (0, []))
        self.assertEqual(run("```console\n  --> src/lib.rs:4:9\n```\n"), (0, []))

    def test_fenced_blocks_skipped(self):
        body = "- Shape:\n\n  ```diff\n  - " + words(30) + "; a; b\n  ```\n"
        self.assertEqual(run(body), (0, []))

    def test_file_inventory(self):
        files = "".join(f"  - `f{i}.ts`: change {i}\n" for i in range(4))
        self.assertEqual(run(shaped(how="Grouped.") + files[: files.index("  - `f3")]), (0, []))
        code, out = run(shaped(how="Grouped.") + files)
        self.assertEqual(code, 0)
        self.assertIn(":8: warning: 4 bullets or How paragraphs each lead with a file path", out[0])
        packages = "".join(f"- `pkg{i}`: 1 -> 2\n" for i in range(5))
        self.assertEqual(run(shaped(how="Toolchain.") + packages), (0, []))
        self.assertEqual(run("## Changes\n\n" + files), (0, []))


class Phrases(unittest.TestCase):
    def test_assertions_without_evidence(self):
        for phrase in ("All tests pass.", "Tested locally.", "It is fully backward compatible.", "Works as expected."):
            code, out = run(f"- `a.ts`: {phrase}\n")
            self.assertEqual(code, 1, phrase)
            self.assertIn("assertion without evidence", out[0])

    def test_self_grading_words(self):
        code, out = run("- `a.ts`: a robust, comprehensive guard that properly handles input\n")
        self.assertEqual(code, 1)
        joined = "\n".join(out)
        for word in ("robust", "comprehensive", "properly"):
            self.assertIn(f'self-grading word "{word}"', joined)

    def test_skipped_steps(self):
        for phrase in (
            "`pnpm dev` was not run.",
            "Not run in dev.",
            "This wasn't tested locally.",
            "Untested in staging.",
            "Didn't run against prod.",
        ):
            code, out = run(f"### Why\n\nBroken.\n\n### Review\n\n{phrase}\n")
            self.assertEqual(code, 1, phrase)
            self.assertIn("manual check", "\n".join(out), phrase)

    def test_unverified_behavior_passes(self):
        body = "### Why\n\nBroken.\n\n### Review\n\nThe retry path never ran against the real API.\n"
        self.assertEqual(run(body), (0, []))

    def test_plain_claims_pass(self):
        self.assertEqual(run("- `a.ts`: the guard rejects empty input; `guard.test.ts` fails on main\n"), (0, []))


class DefaultShape(unittest.TestCase):
    def test_good_fixture_is_clean(self):
        self.assertEqual(run(fixture("good.md"), fixture("good.files").splitlines()), (0, []))

    def test_dense_fixture_is_flagged(self):
        body = fixture("dense.md")
        self.assertNotIn("auto-generated comment", body)
        code, out = run(body, fixture("good.files").splitlines())
        self.assertEqual(code, 1)
        joined = "\n".join(out)
        for message in (
            "Why opens with the change",
            "warning: 16 bullets or How paragraphs each lead with a file path",
            "warning: more than one semicolon",
            'assertion without evidence "All tests pass"',
            'self-grading word "robust"',
            "`CHANGELOG.md` is not in the diff",
            "run-in label **Testing.**",
            "### Review has nothing under it",
            "ticket line above ### Why",
        ):
            self.assertIn(message, joined)

    def test_minimal_body_is_why_alone(self):
        self.assertEqual(run(shaped()), (0, []))
        self.assertEqual(run(shaped(ticket="Closes #1.")), (0, []))

    def test_ticket_forms_open_why(self):
        for ticket in ("#12", "fixes PROJ-9", "Relates to [PROJ-9](https://x.atlassian.net/browse/PROJ-9)."):
            self.assertEqual(run(shaped(ticket=ticket)), (0, []))

    def test_ticket_above_why(self):
        code, out = run("Closes #1\n\n" + shaped())
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1)
        self.assertIn(":1: ticket line above ### Why", out[0])

    def test_ticket_line_does_not_hide_the_opener(self):
        code, out = run(shaped(ticket="Closes #1", why="Adds a tab."))
        self.assertEqual(code, 1)
        self.assertIn("Why opens with the change", out[0])

    def test_ticket_alone_is_an_empty_why(self):
        code, out = run("### Why\n\nCloses #1\n")
        self.assertEqual(code, 1)
        self.assertIn("### Why has nothing under it", out[0])

    def test_nothing_above_the_first_section(self):
        code, out = run("Some preamble.\n\n" + shaped())
        self.assertEqual(code, 1)
        self.assertIn("nothing goes above ### Why", out[0])

    def test_why_or_what_opens(self):
        code, out = run("### How\n\nFirst.\n\n### Why\n\nSecond.\n")
        self.assertEqual(code, 1)
        self.assertIn("### How comes after ### Why or ### What", "\n".join(out))
        for body in (
            "### What\n\nA tab.\n\n### How\n\nReused.\n",
            "### What\n\nA tab.\n\n### Why\n\nIt broke.\n\n### How\n\nReused.\n",
            "### Why\n\nIt broke.\n\n### What\n\nSame behavior.\n",
        ):
            self.assertEqual(run(body), (0, []), body)

    def test_ticket_above_what(self):
        code, out = run("Closes #1\n\n### What\n\nA tab.\n")
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1)
        self.assertIn(":1: ticket line above ### What", out[0])

    def test_ticket_opens_what(self):
        self.assertEqual(run("### What\n\n[PROJ-9](https://x/browse/PROJ-9)\n\nA tab.\n"), (0, []))
        code, out = run("### What\n\nCloses #1\n")
        self.assertEqual(code, 1)
        self.assertIn("### What has nothing under it", out[0])

    def test_why_or_what_required_when_shaped(self):
        code, out = run("### How\n\nAlone.\n")
        self.assertEqual(code, 1)
        self.assertIn("no ### Why or ### What section", "\n".join(out))

    def test_file_led_how_paragraphs(self):
        paras = "\n\n".join(f"`f{i}.ts` now does thing {i}." for i in range(4))
        code, out = run(shaped(how=paras))
        self.assertEqual(code, 0)
        self.assertIn("warning: 4 bullets or How paragraphs each lead with a file path", out[0])
        self.assertEqual(run("### What\n\n" + paras + "\n"), (0, []))
        code, out = run("### Why\n\nx\n\n### How\n" + paras + "\n")
        self.assertEqual(code, 0)
        self.assertIn("warning: 4 bullets or How paragraphs each lead with a file path", out[0])

    def test_wrapped_how_paragraph_counts_once(self):
        wrapped = "The guard moved.\n" + "".join(f"`f{i}.ts` and\n" for i in range(4)) + "the rest share it."
        self.assertEqual(run(shaped(how=wrapped)), (0, []))
        bullet = "- The guard moved:\n" + "".join(f"  `f{i}.ts` and\n" for i in range(4)) + "  the rest."
        self.assertEqual(run(shaped(how=bullet)), (0, []))

    def test_why_openers(self):
        for opener in ("This PR adds", "This change moves", "Adds a", "Introduces the", "Updates the"):
            code, out = run(shaped(why=f"{opener} thing."))
            self.assertEqual(code, 1, opener)
            self.assertIn(":3: Why opens with the change", out[0])
        self.assertEqual(run(shaped(why="The thing was missing, so adds failed.")), (0, []))

    def test_run_in_labels_are_errors(self):
        code, out = run(shaped() + "\n**Testing.** ran it\n")
        self.assertEqual(code, 1)
        self.assertIn("run-in label **Testing.**: use a ### heading", out[0])

    def test_run_in_body_without_headings_passes(self):
        self.assertEqual(run("**Why.** Nothing closed the last tab.\n"), (0, []))

    def test_warnings_pass_errors_fail(self):
        code, out = run(shaped(why="- a; b; c", how="A robust fix."))
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 2)
        self.assertEqual(sum(":3: warning:" in line for line in out), 1)

    def test_empty_section(self):
        code, out = run(shaped() + "\n### Review\n")
        self.assertEqual(code, 1)
        self.assertIn("### Review has nothing under it", out[0])
        self.assertEqual(run(shaped(how="| a | b |\n| - | - |\n| 1 | 2 |")), (0, []))
        self.assertEqual(run(shaped(how="```text\ntree\n```")), (0, []))

    def test_duplicate_section(self):
        code, out = run(shaped() + "\n### Why\n\nAgain.\n")
        self.assertEqual(code, 1)
        self.assertIn("### Why appears twice", out[0])

    def test_review_closes_the_body(self):
        body = shaped(review="Start in `a.ts`.") + "\n### Before\n\nold\n"
        code, out = run(body)
        self.assertEqual(code, 1)
        self.assertIn("text after ### Review", out[0])
        body = shaped(review="Start in `a.ts`.\nThen `b.ts`.")
        self.assertEqual(run(body), (0, []))

    def test_evidence_between_how_and_review_passes(self):
        body = shaped(how="The cap is gone.") + "\n### Before\n\nold\n\n### After\n\nnew\n\n### Review\n\nLook at `a.ts`.\n"
        self.assertEqual(run(body), (0, []))

    def test_template_bodies_skip_shape_checks(self):
        body = "## Summary\n\nThis PR adds a thing.\n\n## Testing\n\n- ran it\n"
        self.assertEqual(run(body), (0, []))
        for body in (
            "### Summary\n\nA thing.\n\n### What\n\nA tab.\n\n### How\n\nReused.\n",
            "### Description\n\nA thing.\n\n### How\n\nReused.\n",
        ):
            self.assertEqual(run(body, template=True), (0, []), body)
            self.assertEqual(run(body)[0], 1, body)

    def test_heading_above_the_first_section_is_still_checked(self):
        for top in ("## Fix tabs", "### Before\n\nold"):
            code, out = run(top + "\n\n" + shaped(why="This PR adds a tab."))
            self.assertEqual(code, 1, top)
            self.assertIn("nothing goes above ### Why", "\n".join(out), top)
            self.assertIn("Why opens with the change", "\n".join(out), top)

    def test_shape_heading_after_evidence_is_still_checked(self):
        code, out = run("### What\n\nA tab.\n\n### After\n\nnew\n\n### How\n\nReused.\n\n### Review\n")
        self.assertEqual(code, 1)
        self.assertIn("### Review has nothing under it", out[0])


class DiffConsistency(unittest.TestCase):
    def test_named_path_must_be_in_diff(self):
        files = ["src/editor/image-resize.ts", "README.md"]
        self.assertEqual(run("- `image-resize.ts`: resize\n- `README.md`: note\n", files), (0, []))
        self.assertEqual(run("- `src/editor/image-resize.ts`: resize\n", files), (0, []))
        code, out = run("- `image-dialog.tsx`: opens it\n", files)
        self.assertEqual(code, 1)
        self.assertIn("`image-dialog.tsx` is not in the diff", out[0])

    def test_non_paths_ignored(self):
        files = ["a.ts"]
        body = "- `req.body`, `@vue/eslint-config-typescript`, `3.5.17`, `<img src>`, `pnpm test`, `D97`, `width`\n"
        self.assertEqual(run(body, files), (0, []))

    def test_without_files_paths_unchecked(self):
        self.assertEqual(run("- `nowhere.ts`: fine\n"), (0, []))

    def test_test_claim_needs_test_file(self):
        body = shaped(how="Added a test for the empty case.")
        self.assertEqual(run(body, ["src/a.ts", "src/a.test.ts"]), (0, []))
        self.assertEqual(run(body, ["src/a.ts", "tests/test_a.py"]), (0, []))
        self.assertEqual(run(body, ["src/a.ts", "src/__tests__/a.ts"]), (0, []))
        code, out = run(body, ["src/a.ts"])
        self.assertEqual(code, 1)
        self.assertIn("claims a test change, but no test file", out[0])

    def test_existing_test_mention_passes(self):
        body = shaped(how="The listener test covers the press.")
        self.assertEqual(run(body, ["src/a.ts"]), (0, []))

    def test_base_lists_files_from_git(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True)

            git("init", "-q", "-b", "main")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
            with open(os.path.join(repo, "a.py"), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
            git("add", "a.py")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add a")

            def lint(text):
                p = subprocess.run(
                    [sys.executable, "-I", SCRIPT, write(text, ".md"), "--base", "HEAD~1"],
                    capture_output=True, text=True, check=False, cwd=repo,
                )
                return p.returncode, p.stdout

            self.assertEqual(lint("- `a.py`: one\n"), (0, ""))
            code, out = lint("- `b.py`: two\n")
            self.assertEqual(code, 1)
            self.assertIn("`b.py` is not in the diff", out)


class Title(unittest.TestCase):
    def lint(self, title):
        code, out = run(shaped(), title=title)
        return code, "\n".join(out)

    def test_short_outcomes_pass(self):
        for title in (
            "fix: 🐛 keep bots from spending third-party limits",
            "DISC-4526: Add the Site Control tab to prospect details",
            "feat(ui): ✨ choose nord, everforest, solarized or flexoki",
            "Draft: PROJ-1: Run the test suite in parallel",
            "fix: handle `and` in `parse_with`",
            "[PROJ-1] feat!: drop the old API",
            "feat!: drop the old API",
        ):
            self.assertEqual(self.lint(title), (0, ""), title)

    def test_warnings_never_fail(self):
        code, out = self.lint("DISC-4864: Save before closing the WO and keep the draft if a save fails")
        self.assertEqual(code, 0)
        self.assertIn(':title: warning: "and" in the title', out)
        self.assertIn(':title: warning: "if" in the title', out)
        self.assertIn(":title: warning: title runs 61 characters", out)

    def test_length_limit(self):
        self.assertEqual(self.lint("fix: " + "a" * 50), (0, ""))
        code, out = self.lint("fix: " + "a" * 51)
        self.assertEqual(code, 0)
        self.assertIn(":title: warning: title runs 51 characters", out)

    def test_how_clause(self):
        code, out = self.lint("feat: ✨ check out the PR with a leased read token")
        self.assertEqual(code, 0)
        self.assertIn('"with" in the title', out)
        self.assertNotIn('"and"', out)

    def test_body_errors_still_fail(self):
        self.assertEqual(run("### Why\n\nA robust fix.\n", title="fix: x")[0], 1)


class Usage(unittest.TestCase):
    def test_bad_usage(self):
        for args in ([], ["/no/such/file.md"], [write("x\n", ".md"), "--files"], [write("x\n", ".md"), "--nope", "y"],
                     [write("x\n", ".md"), "--files", "a.txt", "--base", "main"],
                     [write("x\n", ".md"), "--title"], [write("x\n", ".md"), "--title", "a", "--title", "b"],
                     [write("x\n", ".md"), "--template", "--template"],
                     [write("x\n", ".md"), "--base", "no-such-ref-xyz"]):
            p = subprocess.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True, check=False)
            self.assertEqual(p.returncode, 2, args)

    def test_missing_files_list(self):
        p = subprocess.run(
            [sys.executable, "-I", SCRIPT, write("x\n", ".md"), "--files", "/no/such/list.txt"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(p.returncode, 2)


class Examples(unittest.TestCase):
    def test_examples_lint_clean(self):
        with open(EXAMPLES, encoding="utf-8") as fh:
            bodies = re.findall(r"^````markdown\n(.*?)^````$", fh.read(), re.DOTALL | re.MULTILINE)
        self.assertEqual(len(bodies), 6)
        for body in bodies:
            self.assertEqual(run(body), (0, []), body.splitlines()[2])


if __name__ == "__main__":
    unittest.main()
