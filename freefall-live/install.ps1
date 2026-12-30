# Sets up freefall-live in this folder. Nothing is installed system-wide.
#   powershell -ExecutionPolicy Bypass -File install.ps1             set up and check
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Register   also add it to Claude Code (user scope)
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Unregister remove it from Claude Code
param([switch]$Register, [switch]$Unregister)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$py = Join-Path $here '.venv\Scripts\python.exe'
$server = Join-Path $here 'server.py'

function Find-Claude {
    # Not claude.ps1: PowerShell would swallow the -- below.
    foreach ($name in 'claude.exe', 'claude.cmd') {
        $found = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { return $found.Source }
    }
}

if ($Unregister) {
    $claude = Find-Claude
    if (-not $claude) { throw 'The claude command was not found. Remove freefall-live from ~/.claude.json by hand.' }
    & $claude mcp remove --scope user freefall-live
    exit $LASTEXITCODE
}

if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
    throw 'freefall-live needs 64-bit (x64) Windows 10 or 11.'
}
$want = ((Get-Content (Join-Path $here 'bin\SHA256SUMS') -TotalCount 1) -split '\s+')[0]
$have = (Get-FileHash (Join-Path $here 'bin\freefall_hands.dll') -Algorithm SHA256).Hash
if ($want -ne $have) { throw 'bin\freefall_hands.dll does not match bin\SHA256SUMS. Get a fresh copy or build native\ yourself.' }

if (-not (Test-Path $py)) {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv venv --python 3.13 (Join-Path $here '.venv')
        if ($LASTEXITCODE) { throw 'uv could not create the environment.' }
    } else {
        $made = $false
        foreach ($try in @('py', '-3'), @('python')) {
            if (-not (Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
            $extra = @($try | Select-Object -Skip 1)
            & $try[0] @extra -c "import struct, sys; sys.exit(not (sys.version_info >= (3, 11) and struct.calcsize('P') == 8))"
            if ($LASTEXITCODE) { continue }
            & $try[0] @extra -m venv (Join-Path $here '.venv')
            if (-not $LASTEXITCODE) { $made = $true; break }
        }
        if (-not $made) { throw 'Needs 64-bit Python 3.11 or newer, or uv. For example: winget install Python.Python.3.13' }
    }
}
$lock = Join-Path $here 'requirements.txt'
if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv pip install --python $py --require-hashes -r $lock
} else {
    & $py -m pip install --disable-pip-version-check --require-hashes -r $lock
}
if ($LASTEXITCODE) { throw 'The Python packages could not be installed.' }

& $py -I -X utf8 -B $server --check
if ($LASTEXITCODE) { throw 'The check failed, see the FAIL lines above.' }

if ($Register) {
    $claude = Find-Claude
    if (-not $claude) { throw 'Set up, but the claude command was not found. HOWTO.md shows the entry to add by hand.' }
    & $claude mcp add --scope user freefall-live -- $py -I -X utf8 -B $server
    if ($LASTEXITCODE) { throw 'Set up, but Claude Code did not accept the entry. If freefall-live is already there, run -Unregister first.' }
    Write-Output 'Registered. Start a new Claude Code session to use it.'
} else {
    Write-Output 'Ready. Run again with -Register to add it to Claude Code.'
}
