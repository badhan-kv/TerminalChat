<#
.SYNOPSIS
    One-time setup for TerminalChat: installs Python
    dependencies and adds a `TerminalChat` launch function to your PowerShell
    profile, pointing at this clone.

.USAGE
    From the cloned repo directory:  .\setup.ps1
#>

$ErrorActionPreference = "Stop"

$ProjectDir = $PSScriptRoot
$ChatPyPath = Join-Path $ProjectDir "chat.py"
$Marker = "# TerminalChat - added by setup.ps1"

Write-Host "Installing Python dependencies..."
pip install -r (Join-Path $ProjectDir "requirements.txt")

$ProfileDir = Split-Path $PROFILE -Parent
if (-not (Test-Path $ProfileDir)) {
    New-Item -ItemType Directory -Path $ProfileDir -Force | Out-Null
}
if (-not (Test-Path $PROFILE)) {
    New-Item -ItemType File -Path $PROFILE -Force | Out-Null
}

$existing = Get-Content $PROFILE -Raw -ErrorAction SilentlyContinue
if ($existing -and $existing.Contains($Marker)) {
    Write-Host "'TerminalChat' function already set up in `$PROFILE - skipping."
} else {
    $block = @"

$Marker
function TerminalChat {
    python "$ChatPyPath" --style short @args
}
function TerminalChatNorm {
    python "$ChatPyPath" --style norm @args
}
"@
    Add-Content -Path $PROFILE -Value $block -Encoding utf8
    Write-Host "Added 'TerminalChat' function to `$PROFILE ($PROFILE)."
}

Write-Host ""
Write-Host "Setup complete. Open a NEW PowerShell window and run 'TerminalChat' from any directory."
Write-Host "First run will prompt for your Gemini and Tavily API keys - see GETTING_API_KEYS.md."
