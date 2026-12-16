# Voice

Read at §4, before the first draft. Section numbers (§1, §3, §5) and Principle point to SKILL.md.

## Contents

- Default shape
- Why, What, How, Evidence, Review
- With a template
- Examples

Applies to the body. The title follows the shape from §1 exactly, emoji and all.

**Default shape** (no template). Up to four `###` headings: Why, What, How, Review. Always headings, never bold run-in labels. A heading exists only when it has something under it. The type of the main change (from §4) sets which sections lead:

| Main change | Sections |
| --- | --- |
| fix, perf | Why, How |
| feat | What, How |
| refactor | Why, What |
| chore, docs, ci, build, test | What, Why |

How follows whenever it has something; for a feat or a refactor it is often empty. Review comes last whenever it has something. A mixed change keeps the order of its main change and adds the section its other part needs: a feature carrying a real fix is What, Why, How. A side change too small for its own reason gets one line under How.

Inside a section use whatever tells the story: a list for same-shaped items, a table for a series of pairs or for same-shaped cases with different outcomes, a ```` ```console ```` fence for a command or its output, a file tree or two-column table for a structure that changed, a Mermaid flowchart or sequence diagram for a flow, call path, or state machine across more than two components, `### Before` / `### After` for screens. Prose is the default; a block earns its place by being clearer than the sentence it replaces, and it replaces that sentence rather than sitting beside it.

A diagram draws the real mechanism (the files, calls, events, and states in the diff), not a picture of the domain, in a `mermaid` fence after one sentence that says what it shows; screen readers get nothing from the drawing. Keep it small, skip `alt`/`else` unless the branch is the point, and don't walk its edges again in prose. A change with one or two moving parts gets no diagram. A file tree is the one plain-text drawing: arrows or boxes in a plain fence are a lint error.

```markdown
### Why            (or ### What, by type)

<ticket reference, alone, if there is one>

<The first of the two sentences from §4, then what it needs.>

### How

<The main idea, then the decisions it forced.>

<Evidence, where a real before and after exists.>

### Review

<What the reviewer should do with this.>
```

The ticket reference is the first line of the first section. No other section names; nothing follows Review except the attribution footer from Principle. The first sentence of each section carries the point.

**Why** answers "what was wrong or missing, and why it mattered", never "what changed". Readable without opening the ticket; short sentences, concrete nouns, no "This PR introduces". A request is a source, not a why: "Logan asked for X" says who, so say what users or the system could not do without it. Asked for more detail, say more about the problem (where it leads, how it showed up, why now), not about the changes.

**What** says what changes for the people who use this code: the behavior a user sees, the screen, the endpoint or API a caller gets, what an operator sees in a run. Never what the diff does: a file or function name in What belongs in How, if anywhere. For a feature, What is the feature as a user meets it, and the after screens sit under it. For a refactor, What says behavior is unchanged and names the test that shows it, or names the one change; reviewers take a bare "no behavior change" from an agent far less often than from a person. For a bump or chore, What names the version and its breaking change, or says the changelog lists none, and the command behind a generated change (a codemod, a formatter run) and any hand edits on top.

**How** holds the decisions, never a walkthrough of the code. Its first sentence is the main idea from §4, in the terms of this codebase. After it, only what a reviewer cannot tell from the diff: the alternative rejected and why, a departure from the codebase's usual pattern, the boundaries (what the change deliberately does not do, and what a reader would wrongly assume it covers), a default that flipped, a gate weakened (a test skipped or deleted, a threshold lowered, a workflow or lint rule changed) and why, and how to undo it when a plain revert won't (a migration, a data change, a flag to flip). A side change gets one line: what it is and why it rode along, never how it works. When the code is hard to follow, a sentence or two on the tricky part (the invariant it keeps, the order that matters, why it runs twice) saves the reviewer rebuilding it. Name the file, symbol, package, or flag ("the 320px cap is gone", not "updated the component"). A sentence that only says what the diff does is cut; an approach that fits in two sentences gets two sentences, and more than three paragraphs means How is narrating the diff or the change is two PRs. A list is for same-shaped items only, one or two short clauses per bullet, at most one semicolon; a sub-list only when each item has its own change. Items sharing one change get a group name on one bullet ("Docs: spec, design, README"). The file inventory, one bullet or paragraph per touched file, is the failure this section exists to prevent; the §5 lint warns at 4 or more that each lead with a file path.

```markdown
- `image-resize.ts`:
  - drag a handle on the right edge to resize; only `width` is saved
  - pointer capture stops `DragSelectionView` from also selecting the node
```

**Evidence** is what a reviewer can't get elsewhere, a real before and after or, for a feature, the after alone: a number, a screenshot, a test that failed and now passes. "Tests pass" is not evidence; the PR shows CI. §3 says what each kind of change gets. It sits right after the sentence it supports: `### Before` / `### After` for screens, a ```` ```console ```` block under the section it supports for a test or command output, a timing as a number in the sentence or a table for several.

**Review** is the one paragraph written to the reviewer, and only from what the user or the session actually said; an invented doubt sends them to the wrong place. A specific feedback request is the single element of a description with the strongest measured effect on review, so write one whenever the user or session gave anything to ask. Its content: the feedback wanted ("design check on the cache key, the rest is mechanical"), where to start in a large diff, which files to spot-check in a generated one, what the author is unsure of, and a behavior left unverified that a reviewer would assume was covered. Say the behavior, not the step skipped: "the retry path never ran against the real API" is actionable; "`pnpm dev` was not run" is not, and a reviewer once said so. Clicking through `pnpm dev` or a staging deploy proves nothing a reviewer can rerun. If a behavior is worth checking, a test checks it: write the test before §5. Review names only what no test here can reach (a real third-party API, production data), as the behavior. The §5 lint flags "not run in dev" wording. Mechanical files (renames, formatter output) go as self-comments on the diff. Coordination talk ("Deploy order", "This merges first", "Follow-up MR") stays in the chat summary: the body is about the change, not the session.

A risk gets one clause in the How sentence it belongs to, only when the reviewer has something specific to check. Don't attribute to a role you can't verify ("reviewer flagged", "per discussion") unless a named reviewer said it in the thread. Same for a referenced PR, ticket, or incident: fetch it and confirm before saying what it did or broke; unverified, state only what's known ("spooked the team", not "broke builds").

Every file the body names must be in the diff, and a claimed test must have a test file behind it; describing work the diff does not contain is what most reliably gets a PR rejected.

What the change holds decides what the body says, not its size. Description length does not predict whether a PR merges; what it says does. Hard-to-follow code gets its tricky part explained, a large diff gets where to start, a generated change gets the command that made it.

No em dashes, en dashes, middle dots, curly quotes, sign-offs, or emoji; the attribution footer from Principle is the one exception, added after the lint. No summary of the summary. No self-grading ("robust", "comprehensive", "properly"). No hedges once a fact is settled. No assertion standing in for evidence ("tests pass", "tested locally", "fully backward compatible"). The §5 lint enforces this section. In the chat turn around the draft, no chatty opener ("Great, let's...") or closing pleasantry ("Let me know if you need anything else!"); start with the content and end with the thing itself or its next-action line.

**With a template**, its headings and order win. Fill each section in this voice: Why's rules where it asks for motivation, What's where it asks what changed, How's where it asks for the approach or implementation. Delete a section with nothing to say rather than writing "N/A", unless agent docs or the template say to keep it. Remove the template's instruction comments; keep a comment that recent merged PRs still carry (a bot or check reads it). An AI disclosure field gets the tool and the extent, truthfully.

## Examples

Each shows how a change shapes its body. None is a form to fill: a body needs only the parts its change calls for, and the rules above still apply.

### A small fix

One file. Once the cause is known the fix is the diff, so the body is a Why alone.

````markdown
### Why

An xy chart drew its series in the library's default inks, not the app's. The chart carries a second `<style>` block for them, and the content security policy drops any block without the nonce, but `mermaid-diagram.tsx` stamped only the first.
````

### A refactor

No behavior should change, and that is the reviewer's question, so What says so and names the test that shows it. The one structural decision goes under How. Nothing specific to check, so no Review.

````markdown
### Why

Closes #261

Every mounted note added its own window `blur` listener, so one blur with ten tabs open ran ten listeners. `NoteSession` says window listeners belong to the workspace, and this was the only one that broke the rule.

### What

Behavior is unchanged: a blur still saves every tab with pending edits. A new `layout.spec.tsx` test types in two tabs and blurs before either 800ms debounce runs; both notes save.

### How

One `blur` listener in `layout.tsx` calls `flushPendingWrites()`, which quit and the updater already use, so `useAutosave` drops its own.
````

### A generated change

A chore: 69 files, most of them a lint rule's autofix. What says what made the rewrites and what was written by hand, Why says what the rule protects, How says why the ready-made plugins lost. Review says where to spot-check.

````markdown
### What

Closes #536

Imports under `src` now follow AGENTS.md and lint enforces it: `./` within a folder, `@/` across folders, never `../`. Most of the 69 files are the rule's own autofix (`pnpm fix`); the hand-written part is `oxlint.config.ts` and `tsconfig.json`.

### Why

No lint rule enforced either half of the convention, so 91 same-folder `@/` imports built up, and six specs reached `fixtures/` with `../../`.

### How

- Same folder: one `no-restricted-imports` override per folder under `src`, listed with `globSync` so a new folder is covered. It flagged exactly the 91 sites.
- Parent: `import/no-relative-parent-imports`, off in the Ultracite preset, is on for `src/**` only.
- Fixtures: specs reach them through a new `@fixtures/*` path, since the Rust crates keep them at the root.

Rejected `@uphold/eslint-plugin-import-direction` and `eslint-plugin-relative-imports-when-same-folder`: both make a whole subtree relative, which would have turned 78 child-folder imports into `./a/b`.

### Review

Design check on one override per folder against a local rule. To spot-check the autofix, `src/data` holds 22 of the 69 files.
````

### A flow across components

A watcher event now reaches the editor through three modules, and a failing test pins the bug. The flow gets a diagram with one sentence before it, the failing test sits under How, and Review asks for one design check and names what no test reaches.

````markdown
### Why

Closes #483

An image kept whatever it first loaded. A file replaced on disk never reached a plain `![](a.png)` until the note reopened, and an image beside an external file never refreshed at all.

### How

The webview serves a loaded URL from its cache, and the asset protocol reads only the path, so a changed file needs a new URL. A watcher report now bumps a version that `imageSrc` appends as `?v=N`:

```mermaid
flowchart LR
  W[index.rs watcher] -->|notes-changed| L[layout.tsx]
  F[window focus] -->|external files| L
  L --> R[image-reloads.ts: bump version]
  R --> S["imageSrc: a.png?v=N"]
  S --> E[editor and viewer refetch]
```

External files have no watcher, so focus stands in for it. A report with no paths, as after a reindex, reloads every open image.

Two fixes rode along: a resize released at the stored width spends no undo, and `layout.tsx` tests watcher paths with `isNoteFile`, since `isNotePath` cut at `#` and read `pics.md#1/c.png` as a note.

With main's source and this branch's tests, 8 layout tests fail:

```console
pnpm vitest run src/layout.spec.tsx -t "load an image again when a change names"
AssertionError: expected [] to strictly equal [ 'plain a', 'a.png' ]
```

### Review

Design check on the `?v=N` cache bust; the rest follows from it. Whether WebKit keeps the old picture painted until the new file decodes is the one behavior no test here reaches.
````

### A feature

A new tab from a ticket. The ticket's reason is a request, so What leads: the tab as a user meets it, with the after screens under it. How names the main idea and the boundaries. Its side changes each get a line, not a paragraph on how they work.

````markdown
### What

[DISC-4526](https://example.atlassian.net/browse/DISC-4526)

Behind `restructure_score_tree`, prospect details show a Site Control tab in Land's place. It holds Land's content and the signing risk sections, which Sentiment keeps too, and its header adds the signing risk tier. Old `/land` links open it. With the flag off, Land is unchanged.

### After

<!-- after --> Site Control on a boundary not yet scored on the new tree.

### How

Site Control reuses Land's sections rather than copying them, and the signing risk sections move into `SigningRiskIndicators.vue` so both tabs render one component. Top Land Owners leaves Constructability, as the ticket asks.

Rode along, each needed once a fourth header box or a second tab existed:

- Header boxes share the row instead of a fixed 31%, which also fixes Nearby Projects.
- Two tabs on one unscored boundary share one scoring run instead of starting two.

### Review

Design check on keying the shared scoring run by boundary. A boundary scored before 2026-08-18 never shows as outdated; that gap is in the Update Score button, not here.
````

### A mixed change

A feature that carries a real fix. The feature leads, so What comes first; the fix needs its own reason, so Why follows; How takes the decisions for both.

````markdown
### What

Closes #612

Notes export to PDF from the palette (Export as PDF) with the theme's fonts and the images at their saved width.

### Why

Exporting exposed that a resized image lost its width on any copy out of the editor: copy and paste wrote `![alt](src)` and dropped the `<img width>` tag, so the PDF and a pasted note both drew it full size.

### How

The PDF renders the same HTML the preview does, through the webview's print, rather than a second renderer that would drift from it. The clipboard now writes the sized tag, with the same serializer save uses.

Out of scope: page breaks inside tables, which the webview's print splits mid-row.
````
