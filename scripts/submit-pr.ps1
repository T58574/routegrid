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

function Invoke-GhRequired {
    param([string[]]$GhArgs)
    $output = & gh @GhArgs 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "gh $($GhArgs -join ' ') failed: $($output -join ' ')"
    }
    return ($output -join "`n").Trim()
}

function Invoke-GhOptional {
    param(
        [string[]]$GhArgs,
        [string]$Warning
    )

    $prevErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & gh @GhArgs *> $null
        if ($LASTEXITCODE -ne 0 -and -not [string]::IsNullOrWhiteSpace($Warning)) {
            Write-Host "Warning: $Warning"
        }
    } finally {
        $ErrorActionPreference = $prevErrorActionPreference
    }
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
    $origin = Invoke-Git -GitArgs @("remote", "get-url", "origin")
    if ($origin -match "github\.com[:/](?<owner>[^/]+)/(?<repo>[^/\.]+)") {
        return $Matches.owner
    }

    throw "Cannot detect repository owner. Run scripts/setup-collab.ps1 first."
}

function Get-ReviewerLogin {
    $reviewer = (& git config --local --get nexus.reviewer) 2>$null
    $reviewer = ($reviewer -join "`n").Trim()
    if (-not [string]::IsNullOrWhiteSpace($reviewer)) {
        return $reviewer
    }

    if (Test-Path ".github/CODEOWNERS") {
        $firstOwner = Select-String -Path ".github/CODEOWNERS" -Pattern "@([A-Za-z0-9-]+)" -AllMatches | Select-Object -First 1
        if ($firstOwner -and $firstOwner.Matches.Count -gt 0) {
            return $firstOwner.Matches[0].Groups[1].Value
        }
    }

    return ""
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
$reviewer = Get-ReviewerLogin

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

$existingRaw = Invoke-GhRequired -GhArgs @("pr", "list", "--head", $branch, "--base", $defaultBranch, "--json", "number,url", "--limit", "1")

$existing = @()
if (-not [string]::IsNullOrWhiteSpace(($existingRaw -join "`n"))) {
    $existing = ($existingRaw -join "`n") | ConvertFrom-Json
}

if ($existing.Count -gt 0) {
    $prNumber = $existing[0].number
    Write-Host "Updating existing PR #$prNumber..."
    if (-not [string]::IsNullOrWhiteSpace($reviewer)) {
        Invoke-GhOptional -GhArgs @("pr", "edit", "$prNumber", "--add-reviewer", $reviewer) -Warning "could not request reviewer @$reviewer."
    }
    if (-not $NoAutoMerge) {
        Invoke-GhOptional -GhArgs @("pr", "edit", "$prNumber", "--add-label", "automerge") -Warning "could not add label 'automerge'."
    }
} else {
    Write-Host "Creating PR..."
    Invoke-GhRequired -GhArgs @("pr", "create", "--base", $defaultBranch, "--head", $branch, "--title", $Title, "--body", $prBody) | Out-Null
    if (-not [string]::IsNullOrWhiteSpace($reviewer)) {
        Invoke-GhOptional -GhArgs @("pr", "edit", $branch, "--add-reviewer", $reviewer) -Warning "could not request reviewer @$reviewer."
    }
    if (-not $NoAutoMerge) {
        Invoke-GhOptional -GhArgs @("pr", "edit", $branch, "--add-label", "automerge") -Warning "could not add label 'automerge'."
    }
}

$url = Invoke-GhRequired -GhArgs @("pr", "view", $branch, "--json", "url", "-q", ".url")
if (-not [string]::IsNullOrWhiteSpace(($url -join "`n"))) {
    Write-Host "PR ready: $($url -join "`n")"
} else {
    Write-Host "PR is ready. Open repository Pull Requests tab."
}
