# GitHub Collaboration Setup (Owner Approval Flow)

This repository is configured for PR-based collaboration:
- CI checks on each PR (`.github/workflows/pr-checks.yml`)
- Optional auto-merge when label `automerge` is present and all requirements pass (`.github/workflows/auto-merge.yml`)
- PR template (`.github/pull_request_template.md`)
- Code owner rule (`.github/CODEOWNERS`)

## One-time GitHub settings (required)

1. Open repository settings:
   - `Settings -> Branches -> Branch protection rules -> Add rule`
2. Branch name pattern:
   - `main`
3. Enable:
   - `Require a pull request before merging`
   - `Require approvals` = `1`
   - `Require review from Code Owners`
   - `Require status checks to pass before merging` and select `PR Checks / validate`
   - `Restrict who can push to matching branches` (optional but recommended) and allow only owner/admins
4. Open:
   - `Settings -> General -> Pull Requests`
5. Enable:
   - `Allow auto-merge`

## Day-to-day workflow

1. Friend creates branch:
   - `git checkout -b feat/some-change`
2. Friend pushes branch and opens PR into `main`.
3. CI runs automatically.
4. You review PR and approve if everything is good.
5. Merge options:
   - Manual: click `Squash and merge`
   - Automatic: add label `automerge`, GitHub merges when checks + approval are satisfied

## Important

- If your GitHub username is not `T58574`, update `.github/CODEOWNERS`.
