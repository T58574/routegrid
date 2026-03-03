# GitHub Collaboration Setup (Simple Mode)

This repository now supports a simple team flow:
- Local protection against direct push to `main` (`.githooks/pre-push`)
- One-command submit flow (`scripts/setup-collab.ps1`, `scripts/submit-pr.ps1`)
- One-command verified push flow (`scripts/check-and-push.ps1`)
- PR checks in CI (`.github/workflows/pr-checks.yml`)
- Owner alert on every PR update (`.github/workflows/pr-owner-alert.yml`)
- Optional auto-merge by label `automerge` (`.github/workflows/auto-merge.yml`)

## What your friend needs to do after clone (one time)

Run from repo root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1
```

This configures:
- `pre-push` hook: blocks direct push to `main`/`master`
- local git alias: `git submit`
- local git alias: `git ship`
- reviewer login (auto-detected from `.github/CODEOWNERS`)

## Daily flow for your friend

1. Create branch:
   - `git checkout -b feat/some-change`
2. Make changes.
3. Run one command for PR flow:
   - `git submit`

or direct verified push:
- `git ship`

`git submit` will:
- run quick checks (`python -c "import main"`, `python -m ruff check .`)
- commit local changes (if needed)
- push branch
- create or update PR to `main`
- request review from CODEOWNERS reviewer (for this repo: `@T58574`)
- add `automerge` label (optional behavior, can be disabled with `git submit -- -NoAutoMerge`)

`git ship` will:
- run quick checks (`python -c "import main"` + `ruff` for changed Python files)
- commit local changes (if needed)
- push current branch directly with controlled local hook bypass (`--no-verify`)

## Web UI one-click flow

In chat header there is a button `Проверить и запушить`:
- runs the same check/commit/push flow as `git ship`
- returns a short report in chat when completed

## Owner notifications

On each PR open/update:
- GitHub requests review from owner
- GitHub Action posts owner mention comment in PR with changed files
- owner gets standard GitHub notifications (web/mobile/email, depending on settings)

## Optional owner-side setting

To always get alerts:
- GitHub -> repository -> `Watch` -> `All Activity`

## Important

- If owner username changes, update:
  - `.github/CODEOWNERS`
  - or run setup with explicit reviewer:
    - `powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1 -Reviewer <github_login>`
