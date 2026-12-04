<#
.SYNOPSIS
  Records the owner's verdict on one exact pak binary in releases\ledger.json.
  Run only when the owner has said it; put their words in -Words unchanged.

.PARAMETER Pak
  Pak number; the binary currently in out\release for that slot is the one recorded.
  Use -Sha instead to name a binary directly (first characters of its SHA-256 are enough).
.PARAMETER Status
  approved | partial | rejected | none.   partial = some decisions approved, the build as a whole is not.
.PARAMETER Scope
  What exactly the verdict covers, e.g. 'overall shape; direction of the more detailed head'.
.PARAMETER SeenInGame
  The owner saw THIS binary in the game (not a preview picture, not an earlier build).

.EXAMPLE
  .\Set-Approval.ps1 -Pak 41 -Status rejected -Words 'rough WIP that I am unhappy with' -Scope 'whole build'
#>
[CmdletBinding()]
param(
    [int]$Pak = 0,
    [string]$Sha = '',
    [Parameter(Mandatory)][ValidateSet('approved', 'partial', 'rejected', 'none')][string]$Status,
    [Parameter(Mandatory)][string]$Words,
    [string]$Scope = '',
    [switch]$SeenInGame,
    [string]$Date = (Get-Date -Format 'yyyy-MM-dd')
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force
if (-not $Sha) {
    if ($Pak -lt 1) { Write-Result $false 'give -Pak or -Sha'; exit 1 }
    $f = Join-Path (Get-ProjectRoot) ("out\release\pak{0:D2}_dir.vpk" -f $Pak)
    if (-not (Test-Path -LiteralPath $f)) { Write-Result $false "no release pak for slot $Pak"; exit 1 }
    $Sha = Get-Sha256 $f
}
$ledger = @(Get-Ledger)
$hits = @($ledger | Where-Object { $_.sha256 -like "$Sha*" })
if ($hits.Count -ne 1) { Write-Result $false ("{0} ledger records match '{1}'" -f $hits.Count, $Sha); exit 1 }
$rec = $hits[0]
$entry = [ordered]@{ status = $Status; scope = $Scope; words = $Words; date = $Date; seen_in_game = [bool]$SeenInGame }
$history = @()
if ($rec.PSObject.Properties.Name -contains 'approval_history') { $history = @($rec.approval_history) }
if ($rec.approval -and $rec.approval.status -ne 'none') { $history += $rec.approval }
$rec | Add-Member -NotePropertyName approval -NotePropertyValue $entry -Force
$rec | Add-Member -NotePropertyName approval_history -NotePropertyValue $history -Force
Save-Ledger -Paks $ledger
Write-Result $true ("pak{0:D2} {1} {2}: {3} ({4})" -f [int]$rec.pak, $rec.hero, $rec.sha256.Substring(0, 12), $Status, $Scope)
exit 0
