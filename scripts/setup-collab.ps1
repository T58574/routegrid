param(
    [Alias("Owner")]
    [string]$Reviewer = "",
    [string]$DefaultBranch = "main"
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
    param([string[]]$GitArgs)
    & git @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "git $($GitArgs -join ' ') failed."
    }
}

if (-not (Test-Path ".git")) {
    throw "Run this script from repository root."
}

if (-not (Test-Path ".githooks/pre-push")) {
    throw "Missing .githooks/pre-push. Pull latest repository changes first."
}

Invoke-Git -GitArgs @("config", "--local", "core.hooksPath", ".githooks")
Invoke-Git -GitArgs @("config", "--local", "nexus.defaultBranch", $DefaultBranch)
Invoke-Git -GitArgs @("config", "--local", "alias.submit", "!powershell -ExecutionPolicy Bypass -File scripts/submit-pr.ps1")
Invoke-Git -GitArgs @("config", "--local", "alias.ship", "!powershell -ExecutionPolicy Bypass -File scripts/check-and-push.ps1")

if ([string]::IsNullOrWhiteSpace($Reviewer)) {
    if (Test-Path ".github/CODEOWNERS") {
        $firstOwner = Select-String -Path ".github/CODEOWNERS" -Pattern "@([A-Za-z0-9-]+)" -AllMatches | Select-Object -First 1
        if ($firstOwner -and $firstOwner.Matches.Count -gt 0) {
            $Reviewer = $firstOwner.Matches[0].Groups[1].Value
        }
    }
}

if (-not [string]::IsNullOrWhiteSpace($Reviewer)) {
    Invoke-Git -GitArgs @("config", "--local", "nexus.reviewer", $Reviewer)
}

$gh = Get-Command gh -ErrorAction SilentlyContinue
if ($gh) {
    & gh auth status -h github.com *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "GitHub CLI is installed but not authenticated."
        Write-Host "Run: gh auth login -h github.com"
    }
} else {
    Write-Host "GitHub CLI (gh) is not installed. Install it to auto-create PRs."
}

Write-Host ""
Write-Host "Collaboration setup completed."
Write-Host "Use these commands after making changes:"
Write-Host "  git submit"
Write-Host "  git ship"
Write-Host ""
Write-Host "git submit will:"
Write-Host "  1) Commit your changes (if needed)"
Write-Host "  2) Push your current branch"
Write-Host "  3) Create/update Pull Request to $DefaultBranch"
if (-not [string]::IsNullOrWhiteSpace($Reviewer)) {
    Write-Host "  4) Request review from @$Reviewer"
} else {
    Write-Host "  4) Create PR without explicit reviewer request"
}
Write-Host ""
Write-Host "git ship will:"
Write-Host "  1) Run quick checks (import + ruff)"
Write-Host "  2) Commit local changes (if needed)"
Write-Host "  3) Push current branch directly (with controlled pre-push bypass)"
