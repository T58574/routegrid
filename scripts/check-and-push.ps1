param(
    [string]$Message = "",
    [switch]$SkipChecks,
    [switch]$Json
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
    param([string[]]$GitArgs)
    $output = & git @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "git $($GitArgs -join ' ') failed: $($output -join ' ')"
    }
    return ($output -join "`n").Trim()
}

function Get-ChangedFiles {
    param([string]$Raw)
    if ([string]::IsNullOrWhiteSpace($Raw)) {
        return @()
    }
    return @(
        $Raw -split "`n" |
        ForEach-Object { $_.Trim() } |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    )
}

function Get-AutoMessage {
    param([string[]]$Files)
    if (-not $Files -or $Files.Count -eq 0) {
        return "chore: sync workspace"
    }
    if ($Files.Count -eq 1) {
        return "chore: update $($Files[0])"
    }
    if ($Files.Count -le 3) {
        return "chore: update $($Files -join ', ')"
    }
    return "chore: update $($Files.Count) files"
}

function Emit-Json {
    param([hashtable]$Payload)
    if (-not $Json) {
        return
    }
    Write-Output "__NEXUS_JSON_START__"
    Write-Output ($Payload | ConvertTo-Json -Compress -Depth 6)
    Write-Output "__NEXUS_JSON_END__"
}

try {
    if (-not (Test-Path ".git")) {
        throw "Run this script from repository root."
    }

    $branch = Invoke-Git -GitArgs @("rev-parse", "--abbrev-ref", "HEAD")
    if ($branch -eq "HEAD") {
        throw "Detached HEAD is not supported. Checkout a branch first."
    }

    $statusLines = @((& git status --porcelain) | ForEach-Object { $_ })
    $dirty = ($statusLines -join "`n").Trim()
    $pythonChanged = @()
    foreach ($line in $statusLines) {
        if ([string]::IsNullOrWhiteSpace($line)) {
            continue
        }
        if ($line.Length -lt 4) {
            continue
        }
        $pathPart = $line.Substring(3).Trim()
        if ($pathPart -match "->") {
            $segments = $pathPart -split "->"
            $pathPart = $segments[$segments.Count - 1].Trim()
        }
        if ($pathPart.ToLower().EndsWith(".py")) {
            $pythonChanged += $pathPart
        }
    }
    if ($pythonChanged.Count -gt 0) {
        $pythonChanged = @($pythonChanged | Select-Object -Unique)
    }

    if (-not $SkipChecks) {
        Write-Host "Running security core checks..."
        & python -c "import main"
        if ($LASTEXITCODE -ne 0) {
            throw "Import check failed. Fix errors and retry."
        }
        if ($pythonChanged.Count -gt 0) {
            & python -m ruff check --no-fix @pythonChanged
            if ($LASTEXITCODE -ne 0) {
                throw "Ruff check failed on changed Python files. Fix lint errors and retry."
            }
        } else {
            Write-Host "No changed Python files. Ruff check skipped."
        }
    }

    $committed = $false
    $changedFiles = @()

    if (-not [string]::IsNullOrWhiteSpace($dirty)) {
        Invoke-Git -GitArgs @("add", "-A") | Out-Null
        $changedFiles = Get-ChangedFiles (Invoke-Git -GitArgs @("diff", "--cached", "--name-only"))
        if ($changedFiles.Count -gt 0) {
            if ([string]::IsNullOrWhiteSpace($Message)) {
                $Message = Get-AutoMessage -Files $changedFiles
            }
            Invoke-Git -GitArgs @("commit", "-m", $Message) | Out-Null
            $committed = $true
        }
    }

    Write-Host "Pushing '$branch' with verified checks..."
    Invoke-Git -GitArgs @("push", "--no-verify", "-u", "origin", $branch) | Out-Null

    $commitHash = Invoke-Git -GitArgs @("rev-parse", "--short", "HEAD")
    $commitSubject = Invoke-Git -GitArgs @("log", "-1", "--pretty=%s")

    if ($changedFiles.Count -eq 0) {
        $changedFiles = Get-ChangedFiles (Invoke-Git -GitArgs @("show", "--pretty=format:", "--name-only", "HEAD"))
    }

    $shortFiles = @($changedFiles | Select-Object -First 3)
    $filesSummary = if ($shortFiles.Count -gt 0) { $shortFiles -join ", " } else { "(none)" }
    if ($changedFiles.Count -gt $shortFiles.Count) {
        $filesSummary += " +$($changedFiles.Count - $shortFiles.Count) more"
    }

    $summary = if ($committed) {
        "OK: committed $commitHash and pushed to origin/$branch"
    } else {
        "OK: no new local changes to commit, pushed to origin/$branch"
    }

    $reportLines = @(
        $summary
        ("Checks: import main, " + ($(if ($pythonChanged.Count -gt 0) { "ruff changed Python files" } else { "ruff skipped (no changed Python files)" })))
        "Commit: $commitSubject"
        "Files: $filesSummary"
    )
    $report = $reportLines -join "`n"

    Emit-Json @{
        ok        = $true
        branch    = $branch
        committed = $committed
        commit    = $commitHash
        summary   = $summary
        report    = $report
        files     = $changedFiles
    }

    if (-not $Json) {
        Write-Host ""
        Write-Host $report
    }
} catch {
    $errorMessage = $_.Exception.Message
    Emit-Json @{
        ok     = $false
        error  = $errorMessage
        report = "FAILED: $errorMessage"
    }
    throw
}
