param(
    [ValidateSet('OCR','Vision','OCRVision','Light')][string]$Project = 'OCR',
    [ValidateSet('start','install','check','clean','uninstall')][string]$Mode = 'start',
    [string]$EntryOverride = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$variants = @{
    OCR = @{ Folder='AgentSecretary_OCR'; Entry='agentOCR.py'; Models=@('qwen2.5:7b') }
    Vision = @{ Folder='AgentSecretary_Vision'; Entry='agentVision.py'; Models=@('qwen2.5vl:7b') }
    OCRVision = @{ Folder='AgentSecretary_OCR_Vision'; Entry='agentOCRVision.py'; Models=@('qwen2.5:7b','qwen2.5vl:7b') }
    Light = @{ Folder='AgentSecretary_OCR_Vision_Light'; Entry='agentOCRVisionLight.py'; Models=@('qwen2.5:3b','qwen2.5vl:3b') }
}
$v = $variants[$Project]
$validEntries = @{
    OCR=@('agentOCR.py','agentOCRPydantic.py'); Vision=@('agentVision.py','agentVisionPydantic.py');
    OCRVision=@('agentOCRVision.py'); Light=@('agentOCRVisionLight.py')
}
if ($EntryOverride) {
    if ($validEntries[$Project] -notcontains $EntryOverride) { throw 'Invalid script override.' }
    $v.Entry = $EntryOverride
}
$proj = Join-Path (Join-Path $root 'projects') $v.Folder
$runtime = Join-Path $root 'runtime'
$venv = Join-Path (Join-Path $proj 'Скачанное') 'venv'
$python = Join-Path $venv 'Scripts\python.exe'
$req = Join-Path $proj 'requirements.txt'
$stamp = Join-Path $venv '.requirements.sha256'
$tess = Join-Path $root 'tools\Tesseract-OCR\tesseract.exe'
$port = '127.0.0.1:11435'
$env:OLLAMA_HOST = $port

function Say([string]$msg) { Write-Host "[AgentSecretary] $msg" }
function Fail([string]$msg) { throw $msg }
function CommandPath([string]$name) {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($c -and $c.Source -and (Test-Path $c.Source)) { return $c.Source }
    return $null
}
function PythonPath {
    $candidates = @()
    $py = CommandPath 'py.exe'
    if ($py) {
        foreach ($ver in @('3.11','3.12','3.13')) {
            $test = & $py "-$ver" -c 'import sys;print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $test -and (Test-Path $test)) { return $test }
        }
    }
    foreach ($cmd in @('python.exe','python3.exe')) {
        $c = CommandPath $cmd
        if ($c) {
            $vers = & $c -c 'import sys;print(sys.version_info.major,sys.version_info.minor)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $vers -match '^3 (11|12|13)$') { return $c }
        }
    }
    $roots = @($env:LOCALAPPDATA + '\Programs\Python', $env:ProgramFiles + '\Python311', $env:ProgramFiles + '\Python312')
    foreach ($folder in $roots) {
        if (Test-Path $folder) {
            $found = @(Get-ChildItem $folder -Recurse -Filter python.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -notmatch '\\Scripts\\' } | Select-Object -First 1)
            foreach ($f in $found) {
                $vers = & $f.FullName -c 'import sys;print(sys.version_info.major,sys.version_info.minor)' 2>$null
                if ($LASTEXITCODE -eq 0 -and $vers -match '^3 (11|12|13)$') { return $f.FullName }
            }
        }
    }
    return $null
}
function AcquireTool([string]$label,[string]$wingetId) {
    $wg = CommandPath 'winget.exe'
    if (!$wg) {
        $links = @{ 'Python 3.11'='https://www.python.org/downloads/windows/'; 'Ollama'='https://ollama.com/download/windows'; 'Tesseract OCR'='https://github.com/UB-Mannheim/tesseract/wiki' }
        Say "Download $label: $($links[$label])"
        Fail "winget missing. Download the installer from the link, install it and rerun Установить.bat"
    }
    Say "$label not found. winget can install it."
    $reply = Read-Host "Install $label via winget now? [Y/N]"
    if ($reply -notmatch '^[YyДд]$') { Fail "$label installation cancelled." }
    & $wg install --exact --id $wingetId --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        $links = @{ 'Python 3.11'='https://www.python.org/downloads/windows/'; 'Ollama'='https://ollama.com/download/windows'; 'Tesseract OCR'='https://github.com/UB-Mannheim/tesseract/wiki' }
        Say "Manual installer: $($links[$label])"
        Fail "winget failed. Install manually and rerun Установить.bat"
    }
}
function OllamaPath {
    $p = CommandPath 'ollama.exe'
    if ($p) { return $p }
    foreach ($candidate in @(
        "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe",
        "$env:ProgramFiles\Ollama\ollama.exe"
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}
function ModelsDir {
    # Reuse the explicit model directory without any machine-specific path
    $config = Join-Path $runtime 'models-path.txt'
    if (Test-Path $config) {
        $configured = (Get-Content -LiteralPath $config -Raw -Encoding UTF8).Trim()
        if ($configured) { return $configured }
    }
    if ($env:OLLAMA_MODELS -and (Test-Path (Join-Path $env:OLLAMA_MODELS 'blobs')) -and (Test-Path (Join-Path $env:OLLAMA_MODELS 'manifests'))) {
        Say "Ollama model folder found in environment: $env:OLLAMA_MODELS"
        $reply = Read-Host 'Reuse this existing model folder? [Y/N]'
        if ($reply -match '^[YyДд]$') { return $env:OLLAMA_MODELS }
    }
    $repoModels = Join-Path $root 'tools\OllamaModels'
    if ((Test-Path (Join-Path $repoModels 'blobs')) -and (Test-Path (Join-Path $repoModels 'manifests'))) { return $repoModels }
    Say 'Select an existing OllamaModels folder containing blobs and manifests.'
    Say 'Or select a new folder on a disk with free space for missing models.'
    $target = Read-Host 'Enter the FULL folder path for Ollama models'
    if (!$target -or ![System.IO.Path]::IsPathRooted($target)) { Fail 'Absolute model path is required.' }
    return $target
}
function PortReady {
    try {
        $r = Invoke-RestMethod -Uri "http://$port/api/tags" -Method Get -TimeoutSec 2
        return $true
    } catch { return $false }
}
if ($Mode -eq 'clean') {
    Say "Only generated environment and cache of $($v.Folder) will be removed."
    Say 'Documents, logs, Python sources, Tesseract, installed programs and ALL Ollama models are preserved.'
    $ans = Read-Host 'Type CLEAN to continue'
    if ($ans -cne 'CLEAN') { Say 'Cancelled'; exit 0 }
    if (Test-Path $venv) { Remove-Item -LiteralPath $venv -Recurse -Force }
    Get-ChildItem -LiteralPath $proj -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue | ForEach-Object {
        Remove-Item -LiteralPath $_.FullName -Recurse -Force
    }
    Get-ChildItem -LiteralPath $proj -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force
    Say 'Local generated files removed. No external folders were touched.'
    exit 0
}
if ($Mode -eq 'uninstall') {
    Say 'FULL REMOVAL removes all AgentSecretary projects, tests and working files.'
    Say 'Python, installed Ollama and model folders OUTSIDE this project will NOT be deleted.'
    Say 'Back up Incoming files, categorized files and logs before continuing.'
    $confirmation = Read-Host 'Type DELETE AGENTSECRETARY to remove the entire project folder'
    if ($confirmation -cne 'DELETE AGENTSECRETARY') { Say 'Cancelled'; exit 0 }
    $resolved = [System.IO.Path]::GetFullPath($root).TrimEnd('\')
    $driveRoot = [System.IO.Path]::GetPathRoot($resolved).TrimEnd('\')
    if ($resolved -eq $driveRoot -or (Split-Path $resolved -Leaf) -ne 'AgentSecretary') {
        Fail 'Safety check failed: folder name must be AgentSecretary and cannot be a drive root.'
    }
    Set-Location $env:TEMP
    Remove-Item -LiteralPath $resolved -Recurse -Force
    Say 'Project folder deleted. Shared external model folders were preserved.'
    exit 0
}
if ($Mode -eq 'check') {
    $failed = $false
    $systemPython = PythonPath
    if ($systemPython) { Say "System Python found: $systemPython" } else { Say 'MISSING: Python 3.11-3.13'; $failed = $true }
    if (Test-Path $python) {
        Say "Virtual environment found: $venv"
        $expected = (Get-FileHash -LiteralPath $req -Algorithm SHA256).Hash
        if ((Test-Path $stamp) -and ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $expected)) { Say 'Python dependencies installed' }
        else { Say 'Python dependencies NOT verified; use Установить.bat'; $failed = $true }
    } else { Say 'MISSING: Python project environment; use Установить.bat'; $failed = $true }
    if ($Project -ne 'Vision') {
        if (Test-Path $tess) {
            Say 'Portable Tesseract found'
            $langs = & $tess --list-langs 2>&1 | Out-String
            if ($langs -notmatch '(?m)^rus\s*$' -or $langs -notmatch '(?m)^eng\s*$') {
                Say 'Tesseract rus/eng language data not complete'; $failed = $true
            }
        } else { Say 'MISSING: Tesseract'; $failed = $true }
    }
    $ollama = OllamaPath
    if ($ollama) { Say "Ollama found: $ollama" } else { Say 'MISSING: Ollama'; $failed = $true }
    if (PortReady) {
        Say 'AgentSecretary Ollama server responds on 11435'
        $tags = Invoke-RestMethod -Uri "http://$port/api/tags" -TimeoutSec 10
        $available = @($tags.models | ForEach-Object { $_.name })
        foreach ($m in $v.Models) {
            if ($available -contains $m) { Say "Model ready: $m" }
            else { Say "MISSING MODEL: $m"; $failed = $true }
        }
    } else { Say 'Dedicated Ollama server is not running on 11435'; $failed = $true }
    if ($failed) { Say 'CHECK FAILED. Use Установить.bat first.'; exit 1 }
    Say 'CHECK PASSED. Document classification must be tested separately.'
    exit 0
}
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
if (!(Test-Path $proj)) { Fail "Missing project: $proj" }
if ($root -match '^[Cc]:\\') {
    Say 'WARNING: project is on C:. Move the whole AgentSecretary folder to D: before setup.'
    $ans = Read-Host 'Continue using C: anyway? [Y/N]'
    if ($ans -notmatch '^[YyДд]$') { exit 1 }
}
$models = ModelsDir
if (!(Test-Path $models)) { New-Item -ItemType Directory -Force -Path $models | Out-Null }
$models = (Resolve-Path -LiteralPath $models).Path
$env:OLLAMA_MODELS = $models
[System.IO.File]::WriteAllText((Join-Path $runtime 'models-path.txt'),$models,[System.Text.UTF8Encoding]::new($false))
Say "Model folder: $models"
if (Test-Path "$models\manifests") { Say 'Existing Ollama manifests found; models will be reused.' }
else { Say 'No Ollama manifests found yet. Required models may need downloading.' }

$systemPython = PythonPath
if (!$systemPython) {
    AcquireTool 'Python 3.11' 'Python.Python.3.11'
    $systemPython = PythonPath
}
if (!$systemPython) { Fail 'Python installation requires reopening this terminal or adding Python to PATH.' }
Say "Python: $systemPython"
if (!(Test-Path $python)) {
    Say 'Creating isolated Python environment...'
    & $systemPython -m venv $venv
    if ($LASTEXITCODE -ne 0) { Fail 'Could not create venv.' }
}
if (!(Test-Path $python)) { Fail 'venv Python not found.' }
if (!(Test-Path $req)) { Fail 'requirements.txt not found.' }
$reqHash = (Get-FileHash -LiteralPath $req -Algorithm SHA256).Hash
if (!(Test-Path $stamp) -or (Get-Content -Raw -LiteralPath $stamp) -ne $reqHash) {
    Say 'Installing missing project Python dependencies...'
    & $python -m pip install -r $req
    if ($LASTEXITCODE -ne 0) { Fail 'pip installation failed.' }
    [System.IO.File]::WriteAllText($stamp,$reqHash)
} else { Say 'Python dependencies previously installed.' }

$needsOCR = $Project -ne 'Vision'
if ($needsOCR) {
    if (!(Test-Path $tess)) {
        AcquireTool 'Tesseract OCR' 'UB-Mannheim.TesseractOCR'
        foreach ($candidate in @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe","${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe")) {
            if (Test-Path $candidate) { $tess = $candidate;break }
        }
    }
    if (!(Test-Path $tess)) { Fail 'Tesseract missing. Add portable Tesseract to tools\Tesseract-OCR.' }
    $env:TESSERACT_CMD = $tess
    & $tess --version 2>&1 | Select-Object -First 1 | Out-Host
}
$ollama = OllamaPath
if (!$ollama) {
    AcquireTool 'Ollama' 'Ollama.Ollama'
    $ollama = OllamaPath
}
if (!$ollama) { Fail 'Ollama not found after installation. Reopen the terminal and retry.' }
if (!(PortReady)) {
    Say "Starting a dedicated Ollama server at $port using $models"
    $process = Start-Process -FilePath $ollama -ArgumentList 'serve' -PassThru -WindowStyle Hidden
    [System.IO.File]::WriteAllText((Join-Path $runtime 'ollama-owned.pid'),[string]$process.Id)
    $ok = $false
    for ($i=0;$i -lt 35;$i++) {
        if (PortReady) { $ok = $true;break }
        Start-Sleep -Milliseconds 500
    }
    if (!$ok) { Fail 'Dedicated Ollama server did not start. Check port 11435.' }
} else {
    Say "Ollama server at $port is responding."
    Say 'IMPORTANT: If this server uses different models, stop it before changing the model path.'
}
$available = @()
try {
    $tags = Invoke-RestMethod -Uri "http://$port/api/tags" -TimeoutSec 15
    $available = @($tags.models | ForEach-Object {$_.name})
} catch { Fail 'Cannot query Ollama model list.' }
foreach ($model in $v.Models) {
    if ($available -contains $model) {
        Say "Model found: $model"
        continue
    }
    Say "Required model is not present: $model"
    $reply = Read-Host "Download $model to $models now? [Y/N]"
    if ($reply -notmatch '^[YyДд]$') { Fail "Model $model unavailable; no download performed." }
    & $ollama pull $model
    if ($LASTEXITCODE -ne 0) { Fail "Download failed: $model" }
}
if ($Mode -eq 'install') {
    Say "Dependencies and models ready for $($v.Folder)."
    Say 'Installation completed. Run Проверить.bat then Запустить.bat.'
    exit 0
}
Say "Running $($v.Entry). Use Ctrl+C to stop."
Push-Location $proj
try {
    & $python (Join-Path $proj $v.Entry)
    if ($LASTEXITCODE -ne 0) { Fail "Agent terminated with exit code $LASTEXITCODE" }
} finally { Pop-Location }
