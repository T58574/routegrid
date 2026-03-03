# Session 51 - 2026-03-03 - GitHub Collaboration Automation

## Done
- Added PR CI workflow for `main` and PRs:
  - `.github/workflows/pr-checks.yml`
  - Runs dependency install, `python -c "import main"`, `python -m ruff check .`
- Added optional label-driven auto-merge workflow:
  - `.github/workflows/auto-merge.yml`
  - Enables GitHub auto-merge when PR has label `automerge`
- Added repository collaboration helpers:
  - `.github/CODEOWNERS`
  - `.github/pull_request_template.md`
  - `docs/github-collaboration.md` (one-time GitHub settings + daily workflow)
- Updated project knowledge:
  - `NEXUS.md` includes `.github/` architecture entry and collaboration notes

## Changed Files
- `.github/workflows/pr-checks.yml`
- `.github/workflows/auto-merge.yml`
- `.github/CODEOWNERS`
- `.github/pull_request_template.md`
- `docs/github-collaboration.md`
- `NEXUS.md`

## Validation
- `python -c "import main"`
- `python -m ruff check .`

## Notes
- Branch protection settings cannot be committed in git; they must be enabled in GitHub repository settings.
- If owner username differs from `T58574`, update `.github/CODEOWNERS`.
