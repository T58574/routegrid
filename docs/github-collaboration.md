# GitHub Collaboration Setup (Simple Mode)

This repository now supports a simple team flow:
- Local protection against direct push to `main` (`.githooks/pre-push`)
- One-command submit flow (`scripts/setup-collab.ps1`, `scripts/submit-pr.ps1`)
- PR checks in CI (`.github/workflows/pr-checks.yml`)
- Owner alert on every PR update (`.github/workflows/pr-owner-alert.yml`)
- Optional auto-merge by label `automerge` (`.github/workflows/auto-merge.yml`)

## What your friend needs to do after clone (one time)

Run from repo root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1 -Owner 0xT58574
```

This configures:
- `pre-push` hook: blocks direct push to `main`/`master`
- local git alias: `git submit`
- target owner for review requests

## Daily flow for your friend

1. Create branch:
   - `git checkout -b feat/some-change`
2. Make changes.
3. Run one command:
   - `git submit`

`git submit` will:
- run quick checks (`python -c "import main"`, `python -m ruff check .`)
- commit local changes (if needed)
- push branch
- create or update PR to `main`
- request review from owner (`@0xT58574`)
- add `automerge` label (optional behavior, can be disabled with `git submit -- -NoAutoMerge`)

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
  - setup command `-Owner ...`
