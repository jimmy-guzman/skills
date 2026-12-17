# Commands

Tools run through `npx` are pinned to a major, so a new major of the tool can't change flags under you. Bump the pin on purpose.

Read only the section for the repo's ecosystem, plus _GitHub Actions_ when the repo has `.github/workflows/`. Each section has _Release age_, _Outdated_, _Update_, and _Pins_. Bun shares pnpm's _Outdated_ and _Update_, so read both sections. _Changelogs_ is shared.

## Contents

- pnpm
- Bun
- uv and pip
- Cargo
- GitHub Actions
- Changelogs

## pnpm

**Release age.** `minimumReleaseAge` (minutes) and `minimumReleaseAgeExclude` in `pnpm-workspace.yaml`. Defaults to 1440 on pnpm 11+. pnpm enforces it on install, and ncu reads it automatically when `--cooldown` isn't passed.

**Outdated.** Use [npm-check-updates](https://github.com/raineorshine/npm-check-updates) (ncu) for the inventory. It picks the version the cooldown allows and handles workspaces. Run it read-only; without `-u` it changes nothing. In a single-package repo, drop `--workspaces --root` from every ncu command here; ncu errors without a workspace.

```sh
npx npm-check-updates@23 --workspaces --root --format group,time      # human-readable, grouped by patch/minor/major
npx npm-check-updates@23 --workspaces --root --target minor           # same-major updates hidden behind a new major
npx npm-check-updates@23 --workspaces --root --jsonUpgraded           # machine-readable
npx npm-check-updates@23 --workspaces --root --format cooldown        # what the release age held back
pnpm outdated -r --long                                            # fallback; shows deprecation notices
```

When the latest version is inside the cooldown, ncu falls back to the newest version that clears it. That's the right default here. List skipped versions under _Held back_.

Run both the default and `--target minor`. The default compares against `latest` only, so when a new major is out it hides the newest release of the current major.

**Update.**

Use `--target semver` for the same-major batch, never `--target minor`. ncu's `minor` treats `0.1 → 0.2` as a minor update, but in `0.x` every minor is a major. `semver` stays inside the caret range `package.json` already declares, which gets `0.x` right. Exact pins don't move under `semver`; bump them one at a time with `--filter`.

```sh
npx npm-check-updates@23 --workspaces --root --target semver -u && pnpm install  # same-major batch
npx npm-check-updates@23 --workspaces --root --filter <pkg> -u && pnpm install   # one package
pnpm update -r --no-save <pkg>                                                # lockfile only, within ranges
```

When the repo's release age is stricter than pnpm's own, run every `pnpm install` and `pnpm update` here with `--config.minimumReleaseAge=<minutes>`. ncu writes a caret range, and a plain install resolves it to a version still inside the window. pnpm 11.1.3+ fails if the lockfile already holds a version inside the window; older versions can install it silently. Report that version and ask; don't rebuild the lockfile.

Run `pnpm peers check` before the bump and again before bisecting (pnpm 11+; on older versions, read the peer warnings from `pnpm install`). Compare the two, and check each candidate's peer ranges. Test packages that require each other together. Use the one-at-a-time command below only for independent updates.

Bisecting a broken batch: `npx npm-check-updates@23 --target semver --doctor -u --doctorInstall "pnpm install" --doctorTest "<repo test command>"`. It bumps and tests one package at a time and keeps only the ones that pass.

Catalogs (`catalog:` in `pnpm-workspace.yaml`): check that ncu updated the catalog entry, not the per-package specifier.

**Pins.** `overrides`, `patchedDependencies`, and `catalog` in `pnpm-workspace.yaml`. Exact versions (no `^` or `~`) in `package.json`. Files in `patches/`.

## Bun

**Release age.** `minimumReleaseAge` (seconds, or on Bun 1.4.4+ a string such as `"3d"`) and `minimumReleaseAgeExcludes` under `[install]` in `bunfig.toml`. Off by default. Bun enforces it on install. Pass it to ncu yourself with `--cooldown <days>`.

**Outdated and update.** The ncu commands from _pnpm_, run with `bunx`, then `bun install` instead of `pnpm install`. When the release age isn't in `bunfig.toml`, or is stricter than it, use `bun install --minimum-release-age <seconds>`, for the same reason as pnpm. Bun before 1.4.4 rejects or silently ignores a day string such as `3d`. ncu detects Bun from the lockfile. With a `catalog` in the root `package.json`, `--jsonUpgraded` leaves out the root's own dependencies; use the `--format group,time` output instead.

**Pins.** `overrides`, `resolutions`, `patchedDependencies`, and `catalog` in the root `package.json`. Exact versions (no `^` or `~`). Files in `patches/`.

## uv and pip

**Release age.** uv: `exclude-newer` and `exclude-newer-package` under `[tool.uv]` in `pyproject.toml` or in `uv.toml`, or the `UV_EXCLUDE_NEWER` environment variable. The value is a date or a duration like `"1 week"`. uv enforces it on lock. pip 26+: `--uploaded-prior-to` (an ISO 8601 date; on 26.1+ also days as `P<n>D`, e.g. `P7D`), also `uploaded-prior-to` in pip.conf or `PIP_UPLOADED_PRIOR_TO`. Older pip has none, so use the bot setting (see SKILL.md).

**Outdated.**

```sh
uv tree --outdated --depth 1              # direct deps with newer versions
uv pip list --outdated                    # everything in the environment
python -m pip list --outdated             # pip without uv, from the project's venv
```

`uv tree --outdated` shows the newest published version, not the newest one `exclude-newer` allows. The lock in _Update_ is the source of truth.

**Update.**

```sh
uv lock --upgrade-package <pkg>           # within ranges
uv add "<pkg>>=<version>"                 # raise a direct dependency's floor
uv lock --upgrade                         # everything, within ranges; only when the scope is "everything"
```

For pip-tools (`requirements.in`), run `uvx pip-compile --upgrade-package <pkg> requirements.in` and never edit the compiled file. For plain pinned `requirements.txt`, edit the pin and confirm with `pip install -r requirements.txt`.

**Pins.** `override-dependencies` and `constraint-dependencies` under `[tool.uv]`. `==` pins in `pyproject.toml` or `requirements.in`. `constraints.txt`.

## Cargo

**Release age.** `registry.global-min-publish-age` and `registries.<name>.min-publish-age` in `.cargo/config.toml`, on Cargo 1.100+. Off by default. Cargo enforces them when it resolves. When the repo's release age comes from elsewhere or is stricter, set it on every Cargo command, since `cargo upgrade` and builds resolve too:

```sh
CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE="<days> days" cargo <command>
```

`cargo upgrade` ignores it when picking a version, so name one that clears it: `cargo upgrade -p <pkg>@<version>`. If a build then says a version `is too new`, lower the requirement; don't set `CARGO_RESOLVER_INCOMPATIBLE_PUBLISH_AGE=allow`.

The setting alone isn't enough: Cargo before 1.100 ignores it, often silently, and the repo's own `registries.<name>.min-publish-age` or `resolver.incompatible-publish-age = "allow"` overrides it. So whenever there's a release age, on any Cargo version, save the original `Cargo.lock` outside the working tree before updating, and run this check on the proposed lockfile before installing or testing it:

```sh
python3 <skill-dir>/scripts/check_cargo_age.py <original-lockfile> Cargo.lock --minutes <minutes>
```

The check needs Python 3.11+ and Cargo's local crates.io sparse index. It checks each new package version, including transitives, and prints when held releases clear in UTC. A nonzero exit blocks the proposed lockfile. For a fresh release, use `cargo update -p <crate>@<current> --precise <eligible>` in the proposed tree or leave the parent update out. Recheck against the original after each resolution. If the index lacks a publication date or a source is outside crates.io, verify its date at the source before accepting it.

**Rust version.** The MSRV-aware resolver (`resolver = "3"`) skips releases that need a newer Rust and prints `(available: v<x>, requires Rust <y>)`. Treat it like a release-age hold: report it and don't raise `rust-version` unless asked.

**Outdated.**

```sh
cargo update --dry-run --verbose          # what a same-major refresh would change, and what's held back
cargo install cargo-edit --locked         # ask first; once, for cargo upgrade
cargo upgrade --dry-run --incompatible    # majors available for direct deps
```

**Update.**

```sh
cargo update -p <pkg>                     # one package, within requirements
cargo update                              # everything, within requirements
cargo upgrade -p <pkg>@<version>          # raise a requirement in Cargo.toml
```

In `0.x`, every minor is a major.

**Pins.** `[patch]` and `[replace]` in the root `Cargo.toml` and `.cargo/config.toml`. `=` requirements.

## GitHub Actions

Use [actions-up](https://github.com/azat-io/actions-up). It scans `.github/` workflows and composite actions, flags majors, and can pin to commit SHAs. `pnpm outdated --include-github-actions` (pnpm 12+) lists them too.

**Release age.** actions-up skips releases younger than 1 day by default and doesn't read any repo config. Pass the repo's setting explicitly with `--min-age <days>`.

**Outdated.**

```sh
npx actions-up@2 --json --min-age <days>    # report only, never writes; see blockedByAge and blockedByMode
```

**Update.**

```sh
npx actions-up@2 --yes --mode minor --style preserve --min-age <days>   # same-major batch, keeping the repo's ref style
```

`--mode minor` treats `v0.1 → v0.2` as a minor update. Check the report for `0.x` actions and handle them as majors.

Keep `--style preserve`: SHA pins stay SHA pins and tags stay tags. Without it, actions-up defaults to `--style sha` and rewrites tags to SHAs. Don't switch styles as a side effect of an update. Runner image (`runs-on`) bumps count as majors.

**Pins.** `# actions-up-ignore` comments, and branch refs like `@main`, which actions-up skips by default.

## Changelogs

Try these in order, and stop at the first source that covers the version range:

```sh
gh release list -R <owner>/<repo> --limit 50                       # find tags in range
gh release view <tag> -R <owner>/<repo> --json body -q .body       # notes for one release
gh api repos/<owner>/<repo>/contents/CHANGELOG.md -q .content | base64 -d
gh api repos/<owner>/<repo>/compare/<old-tag>...<new-tag> -q '.commits[].commit.message'   # no notes at all
```

To find the repo from a package: `pnpm view <pkg> repository.url` (Bun: `bun pm view <pkg> repository.url`), `curl -s https://pypi.org/pypi/<pkg>/json | jq .info.project_urls`, or `curl -s -A update-deps https://crates.io/api/v1/crates/<pkg> | jq .crate.repository`. Monorepo packages often tag as `<pkg>@<version>`, so filter the release list by name.

GitLab-hosted packages: `glab release view <tag> -R <group>/<repo>`.
