# Build BandLab Rescue Windows app + installer. Run on Windows.
# Double-click Build-Windows-Installer.cmd, no Python guide needed.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$Log = Join-Path (Get-Location) "bandlab-rescue-build.log"
"BandLab Rescue build log" | Set-Content -LiteralPath $Log

function Test-PythonCandidate {
  param([string]$Exe, [string[]]$PrefixArgs, [string]$Label, [bool]$IsPath)
  "Trying ${Label}: $Exe $($PrefixArgs -join ' ')" | Add-Content -LiteralPath $Log
  if ($IsPath) {
    if (-not (Test-Path -LiteralPath $Exe)) {
      "  Not present: $Exe" | Add-Content -LiteralPath $Log
      return $null
    }
  } elseif (-not (Get-Command $Exe -ErrorAction SilentlyContinue)) {
    "  Not found on PATH: $Exe" | Add-Content -LiteralPath $Log
    return $null
  }
  $code = "import sys, tkinter; print(sys.executable); print(sys.version); raise SystemExit(0 if sys.version_info >= (3, 11) else 2)"
  & $Exe @PrefixArgs -c $code *>> $Log
  $rc = $LASTEXITCODE
  "  Validation exit code for ${Label}: $rc" | Add-Content -LiteralPath $Log
  if ($rc -eq 0) {
    return @{ Exe = $Exe; PrefixArgs = $PrefixArgs; Label = $Label }
  }
  return $null
}

function Find-Python {
  $local = $env:LocalAppData
  $candidates = @(
    @{ Exe = "python"; PrefixArgs = @(); Label = "python"; IsPath = $false },
    @{ Exe = "python3"; PrefixArgs = @(); Label = "python3"; IsPath = $false },
    @{ Exe = "$local\Programs\Python\Python313\python.exe"; PrefixArgs = @(); Label = "Python 3.13 known path"; IsPath = $true },
    @{ Exe = "$local\Programs\Python\Python312\python.exe"; PrefixArgs = @(); Label = "Python 3.12 known path"; IsPath = $true },
    @{ Exe = "$local\Programs\Python\Python311\python.exe"; PrefixArgs = @(); Label = "Python 3.11 known path"; IsPath = $true },
    @{ Exe = "py"; PrefixArgs = @("-3"); Label = "py -3"; IsPath = $false },
    @{ Exe = "py"; PrefixArgs = @(); Label = "py"; IsPath = $false }
  )
  foreach ($candidate in $candidates) {
    $found = Test-PythonCandidate -Exe $candidate.Exe -PrefixArgs $candidate.PrefixArgs -Label $candidate.Label -IsPath $candidate.IsPath
    if ($found) { return $found }
  }
  return $null
}

$python = Find-Python
if (-not $python) {
  Write-Host "No working Python 3.11 or newer was found. Installing Python automatically with winget..."
  "No valid Python found. Trying winget install once." | Add-Content -LiteralPath $Log
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "winget was not found. See $Log"
  }
  winget install --id Python.Python.3.13 -e --silent --accept-package-agreements --accept-source-agreements *>> $Log
  if ($LASTEXITCODE -ne 0) {
    throw "Automatic Python install failed. See $Log"
  }
  $python = Find-Python
  if (-not $python) {
    throw "Python still not found after install. See $Log"
  }
}
Write-Host "Using $($python.Label)."
"Selected Python: $($python.Label)" | Add-Content -LiteralPath $Log
$prefixArgs = $python.PrefixArgs
& $python.Exe @prefixArgs -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install pyinstaller PySide6
.venv\Scripts\python -m PyInstaller --noconfirm packaging\bandlab-rescue.spec
Write-Host "Built dist\BandLab Rescue\BandLab Rescue.exe"
if (Get-Command iscc -ErrorAction SilentlyContinue) {
  iscc packaging\bandlab-rescue.iss
  Write-Host "Installer built in dist\installer"
} else {
  Write-Host "Inno Setup not found. Zip dist\BandLab Rescue for distribution, or install Inno Setup and rerun."
}
