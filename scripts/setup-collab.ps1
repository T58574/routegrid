param(
    [string]$Owner = "0xT58574",
    [string]$DefaultBranch = "main"
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
    param([string[]]$Args)
    & git @Args
    if ($LASTEXITCODE -ne 0) {
        throw "git $($Args -join ' ') failed."
    }
}

if (-not (Test-Path ".git")) {
    throw "Run this script from repository root."
}

if (-not (Test-Path ".githooks/pre-push")) {
    throw "Missing .githooks/pre-push. Pull latest repository changes first."
}

Invoke-Git @("config", "--local", "core.hooksPath", ".githooks")
Invoke-Git @("config", "--local", "nexus.owner", $Owner)
Invoke-Git @("config", "--local", "nexus.defaultBranch", $DefaultBranch)
Invoke-Git @("config", "--local", "alias.submit", "!powershell -ExecutionPolicy Bypass -File scripts/submit-pr.ps1")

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
Write-Host "Use this command after making changes:"
Write-Host "  git submit"
Write-Host ""
Write-Host "This will:"
Write-Host "  1) Commit your changes (if needed)"
Write-Host "  2) Push your current branch"
Write-Host "  3) Create/update Pull Request to $DefaultBranch"
Write-Host "  4) Request review from @$Owner"
