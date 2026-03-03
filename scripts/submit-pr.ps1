param(
    [string]$Message = "",
    [string]$Title = "",
    [switch]$SkipChecks,
    [switch]$NoAutoMerge
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
    param([string[]]$GitArgs)
    $output = & git @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "git $($GitArgs -join ' ') failed."
    }
    return ($output -join "`n").Trim()
}

function Test-GitHubCliReady {
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $gh) {
        return $false
    }
    & gh auth status -h github.com *> $null
    return ($LASTEXITCODE -eq 0)
}

function Get-RepoOwner {
    $owner = (& git config --local --get nexus.owner) 2>$null
    $owner = ($owner -join "`n").Trim()
    if (-not [string]::IsNullOrWhiteSpace($owner)) {
        return $owner
    }

    $origin = Invoke-Git -GitArgs @("remote", "get-url", "origin")
    if ($origin -match "github\.com[:/](?<owner>[^/]+)/(?<repo>[^/\.]+)") {
        return $Matches.owner
    }

    throw "Cannot detect repository owner. Run scripts/setup-collab.ps1 first."
}

$branch = Invoke-Git -GitArgs @("rev-parse", "--abbrev-ref", "HEAD")
if ($branch -eq "HEAD") {
    throw "Detached HEAD is not supported. Checkout a branch first."
}
if ($branch -in @("main", "master")) {
    throw "Current branch '$branch' is protected. Create a feature branch first."
}

$defaultBranch = (& git config --local --get nexus.defaultBranch) 2>$null
$defaultBranch = ($defaultBranch -join "`n").Trim()
if ([string]::IsNullOrWhiteSpace($defaultBranch)) {
    $defaultBranch = "main"
}

if (-not $SkipChecks) {
    Write-Host "Running quick checks..."
    & python -c "import main"
    if ($LASTEXITCODE -ne 0) {
        throw "Import check failed. Fix errors and retry."
    }
    & python -m ruff check .
    if ($LASTEXITCODE -ne 0) {
        throw "Ruff check failed. Fix lint errors and retry."
    }
}

$dirty = (& git status --porcelain) -join "`n"
if (-not [string]::IsNullOrWhiteSpace($dirty)) {
    Invoke-Git -GitArgs @("add", "-A") | Out-Null
    $staged = Invoke-Git -GitArgs @("diff", "--cached", "--name-only")
    if (-not [string]::IsNullOrWhiteSpace($staged)) {
        if ([string]::IsNullOrWhiteSpace($Message)) {
            $Message = "chore: update $branch"
        }
        Invoke-Git -GitArgs @("commit", "-m", $Message) | Out-Null
    }
}

Write-Host "Pushing branch '$branch'..."
Invoke-Git -GitArgs @("push", "-u", "origin", $branch) | Out-Null

if (-not (Test-GitHubCliReady)) {
    Write-Host "Branch pushed, but GitHub CLI is not ready."
    Write-Host "Run: gh auth login -h github.com"
    Write-Host "Then create PR manually in GitHub."
    exit 0
}

$owner = Get-RepoOwner

if ([string]::IsNullOrWhiteSpace($Title)) {
    $lastSubject = Invoke-Git -GitArgs @("log", "-1", "--pretty=%s")
    if ([string]::IsNullOrWhiteSpace($lastSubject)) {
        $Title = "Update: $branch"
    } else {
        $Title = $lastSubject
    }
}

$prBody = @"
Automated PR from `scripts/submit-pr.ps1`.

Please review this change.
"@

$existingRaw = & gh pr list --head $branch --base $defaultBranch --json number,url --limit 1
if ($LASTEXITCODE -ne 0) {
    throw "Failed to query existing pull requests."
}

$existing = @()
if (-not [string]::IsNullOrWhiteSpace(($existingRaw -join "`n"))) {
    $existing = ($existingRaw -join "`n") | ConvertFrom-Json
}

if ($existing.Count -gt 0) {
    $prNumber = $existing[0].number
    Write-Host "Updating existing PR #$prNumber..."
    & gh pr edit $prNumber --add-reviewer $owner *> $null
    if (-not $NoAutoMerge) {
        & gh pr edit $prNumber --add-label automerge *> $null
    }
} else {
    Write-Host "Creating PR..."
    & gh pr create --base $defaultBranch --head $branch --title $Title --body $prBody --reviewer $owner
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create PR."
    }
    if (-not $NoAutoMerge) {
        & gh pr edit $branch --add-label automerge *> $null
    }
}

$url = & gh pr view $branch --json url -q .url
if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($url -join "`n"))) {
    Write-Host "PR ready: $($url -join "`n")"
} else {
    Write-Host "PR is ready. Open repository Pull Requests tab."
}
