# AGENTS.md — MINCS Project Guidelines

This file defines the coding standards, architectural rules, testing requirements,
and commit message conventions for AI agents and contributors working on MINCS.

## 1. Core Philosophy & Educational Purpose

- **Pure POSIX Shell (`#!/bin/sh`)**: Every script must run on strict POSIX
  shells (`dash`, BusyBox `ash`). Do not use Bashisms (arrays, `[[ ... ]]`,
  process substitution, `echo -n`/`-e`, `local`).
- **Daemonless & Minimal**: Rely only on standard Linux kernel primitives via
  CLI tools (`unshare`, `mount`, `pivot_root`, `setpriv`, `nsenter`, `ip`,
  `nft`/`iptables`). Do not re-introduce `capsh` (`libcap`) dependencies.
- **Educational Reference**: MINCS is also used by learners studying how Linux
  containers work internally. Always keep clear `#` comments explaining *why*
  each kernel primitive or flag is used, and preserve `:;: 'Step description' ;:`
  trace markers so `--debug` (`set -x`) reads like a step-by-step walkthrough.

## 2. Coding Standards

- Enable `set -eu` in all executable scripts and guard optional variables with
  `${VAR:-}`.
- Use **2-space indentation** consistently.
- Use `[ ... ]` instead of legacy `test ...`.
- Use `$(...)` instead of backticks, `printf` instead of `echo -n`/`-e`, and
  `command -v` instead of `which`.
- Quote all variable expansions (`"$VAR"`, `"$@"`) unless word-splitting is
  explicitly required (document intentional cases with `# shellcheck disable=SC2086`).
- Avoid `A && B || C` patterns (use explicit `if ...; then ...; fi`) to keep
  `shellcheck -s sh` clean.
- Ensure `/usr/sbin` and `/sbin` are appended to `PATH` in entrypoints so
  non-root users on Debian-based systems can locate `pivot_root`, `chroot`,
  `ip`, and `nft`.
- Preserve original exit status (`_rc=$?`) in `EXIT` trap handlers.
- Always pass `-n` (`--no-mtab`) to `umount` after `pivot_root`.

## 3. Rootless & Security Rules

- Non-root invocations automatically enable rootless mode (`MINC_ROOTLESS=1`).
- By default, rootless mode preserves the invoking user's UID/GID (`keep-id`
  via `unshare --map-current-user --keep-caps`, dropping ambient/inheritable
  capabilities via `setpriv --ambient-caps=-all --inh-caps=-all` in
  `minc-leash`). When `--user 0` (virtual root) or an alternate UID/GID is
  requested, prefer `unshare --map-root-user --map-auto` when
  `newuidmap`/`newgidmap` and `/etc/subuid` are available; fall back to
  `--map-root-user`.
- Rootless OverlayFS prefers Linux 5.11+ kernel `userxattr`, falling back to
  `fuse-overlayfs -o squash_to_uid=$UID,squash_to_gid=$GID,nosuid` in keep-id
  mode or `fuse-overlayfs -o squash_to_root,nosuid` in virtual-root mode.
- Mount synthetic `/dev` `tmpfs` with `mode=0755,nosuid` (never default `1777`
  sticky mode) to avoid `EACCES` under `fs.protected_regular >= 1`.
- Clean up directories that may contain subuid-owned files using `rm_rf_safe`
  (falling back to `unshare --user --map-root-user --map-auto rm -rf`).
- Attach `pasta` to the container PID from outside (`unshare -n` + `pasta PID`)
  rather than wrapping `unshare` inside `pasta`.
- Scrub `DISPLAY` and `XAUTHORITY` in `minc-leash` unless `-X`/`--X11` is set.

## 4. Testing Requirements

Before committing changes, run:

- Syntax & lint gate: `./runtests.sh test.d/04_features/00_posix_syntax.sh`
  (runs `sh -n` on all scripts and `shellcheck -s sh` on all core scripts).
- Rootless test suite: `./runtests.sh --rootless test.d/00_basic test.d/04_features`
  (and include `test.d/02_marten` when network access is available).
- Root-only tests must declare `# requires: root` after `# description:` and
  invoke privileged operations via the `run_root` helper from `runtests.sh`.

## 5. Commit Policy & Commit Message Convention

- **Atomic commits**: Split changes into individual, reviewable logical units.
  Never stage untracked workspace clutter (`git add` explicit file paths only).
- **Commit message format**: Write a concise subject line (`<scope>: <summary>`)
  followed by a structured body with **Why**, **What**, and **How** sections
  of 3–4 lines each:

```text
<scope>: <concise summary>

Why:
<3-4 lines explaining the problem, motivation, or background that makes
this change necessary.>

What:
<3-4 lines describing the observable behavior change, new capability, or
fix introduced by this commit.>

How:
<3-4 lines summarizing the technical implementation approach and key files
or kernel/tool mechanisms used.>
```
