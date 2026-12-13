[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$Setup, [switch]$SetupOnly, [switch]$Interactive,
    [switch]$Desktop, [switch]$Cli, [switch]$CreateShortcut,
    [string]$ShortcutDirectory = '', [string]$Project = '', [string]$Python = '',
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Arguments
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = [Console]::OutputEncoding
$studioRoot = $PSScriptRoot
$venvPython = Join-Path $studioRoot '.venv\Scripts\python.exe'
$venvPythonw = Join-Path $studioRoot '.venv\Scripts\pythonw.exe'
$pythonDownload = 'https://www.python.org/downloads/windows/'

function Show-LaunchError([string]$Message) {
    Write-Host $Message -ForegroundColor Red
    if ($Desktop) {
        try { Add-Type -AssemblyName System.Windows.Forms; [void][Windows.Forms.MessageBox]::Show($Message, 'DosCoi Translation Studio', 'OK', 'Error') } catch { }
    }
}
function Get-PythonInfo([string]$Executable) {
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $null }
    try {
        $text = & $Executable -c 'import sys,json,platform; print(json.dumps(dict(version=list(sys.version_info[:3]),bits=64 if sys.maxsize>2**32 else 32,implementation=platform.python_implementation())))' 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        return ($text | ConvertFrom-Json)
    } catch { return $null }
}
function Test-CompatiblePython($Info) {
    return $null -ne $Info -and $Info.implementation -eq 'CPython' -and $Info.bits -eq 64 -and ($Info.version[0] -eq 3 -and $Info.version[1] -ge 11 -and $Info.version[1] -lt 16)
}
function Find-CompatiblePython {
    $candidates = @()
    if ($Python) { $candidates += $Python }
    else {
        $pyCommand = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($pyCommand) {
            foreach ($line in (& $pyCommand.Source -0p 2>$null)) {
                if ($line -match '([A-Za-z]:\\.*python(?:[0-9.]*)?\.exe)\s*$') { $candidates += $Matches[1] }
            }
        }
        $pythonRoot = Join-Path $env:LOCALAPPDATA 'Programs\Python'
        if (Test-Path -LiteralPath $pythonRoot) {
            $candidates += Get-ChildItem -LiteralPath $pythonRoot -Directory | Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'python.exe' }
        }
        $candidates += Get-Command python.exe -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' } | ForEach-Object Source
    }
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (Test-CompatiblePython (Get-PythonInfo $candidate)) { return $candidate }
    }
    throw "64-bit CPython 3.11-3.15 was not found / 対応するPythonが見つかりません。`nInstall a supported current 64-bit CPython from $pythonDownload`nインストール後にSetup.batを再実行してください。"
}
function Quote-WindowsArgument([string]$Value) {
    # Windows CRT argv quoting, not a shell command or Invoke-Expression.
    if ($Value.Length -gt 0 -and $Value -notmatch '[\s"]') { return $Value }
    return '"' + [regex]::Replace([regex]::Replace($Value, '(\\*)"', '$1$1\"'), '(\\+)$', '$1$1') + '"'
}
function Write-DesktopShortcut {
    $folder = $ShortcutDirectory
    if (-not $folder) { $folder = [Environment]::GetFolderPath('Desktop') }
    if (-not (Test-Path -LiteralPath $folder -PathType Container)) { throw 'Shortcut folder does not exist / ショートカットの保存先がありません。' }
    $path = Join-Path $folder 'DosCoi Translation Studio.lnk'
    if (Test-Path -LiteralPath $path) {
        if (-not $Interactive -or (Read-Host 'Shortcut exists. Replace? [y/N] / 既存ショートカットを置換しますか') -notmatch '^[Yy]$') {
            Write-Host 'Shortcut left unchanged / 既存ショートカットは保持しました。'; return
        }
    }
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = Join-Path $studioRoot 'DosCoi Translation Studio.bat'
    $link.WorkingDirectory = $studioRoot
    $link.IconLocation = (Join-Path $studioRoot 'app\gui\assets\doscoi.ico') + ',0'
    $link.Description = 'DosCoi Translation Studio - Build your own translation pipeline.'
    $link.WindowStyle = 7
    $link.Save()
    Write-Host "Shortcut created / ショートカットを作成しました: $path"
}

$pushed = $false
try {
    if ($SetupOnly -and -not $Setup) { throw 'SetupOnly requires Setup.' }
    if ($Desktop -and $Cli) { throw 'Desktop and Cli cannot be combined.' }
    Push-Location -LiteralPath $studioRoot; $pushed = $true
    if ($Setup) {
        Write-Host 'DosCoi setup / 初回セットアップ'
        if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            $selectedPython = Find-CompatiblePython
            Write-Host "Python: $selectedPython"
            & $selectedPython -m venv (Join-Path $studioRoot '.venv')
            if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv / 仮想環境の作成に失敗しました。書込権限と空き容量を確認してください。' }
        }
        if (-not (Test-CompatiblePython (Get-PythonInfo $venvPython))) {
            throw 'Existing .venv is invalid or unsupported / 既存の仮想環境が使用できません。アプリ終了後に.venvを別名へ退避し、Setup.batを再実行してください。モデルやプロジェクトは削除しないでください。'
        }
        Write-Host 'Installing audited pip bootstrap / 監査済みpipを準備します。'
        & $venvPython -m pip --isolated install --disable-pip-version-check --no-input --only-binary=:all: --index-url https://pypi.org/simple --cache-dir (Join-Path $studioRoot 'private/package-cache') -r (Join-Path $studioRoot 'requirements-bootstrap.txt')
        if ($LASTEXITCODE -ne 0) { throw 'pip bootstrap failed / pipの更新に失敗しました。ネットワーク接続を確認してSetup.batを再実行してください。' }
        Write-Host 'Installing declared Python libraries only / 宣言済みPythonライブラリを導入します。モデル・推論サーバーは取得しません。'
        & $venvPython -m pip --isolated install --disable-pip-version-check --no-input --only-binary=:all: --index-url https://pypi.org/simple --cache-dir (Join-Path $studioRoot 'private/package-cache') -r (Join-Path $studioRoot 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed / ライブラリ導入に失敗しました。上のpipエラー、ネットワーク接続、空き容量、対応Pythonを確認し、Setup.batを再実行してください。' }
    }
    if (-not (Test-CompatiblePython (Get-PythonInfo $venvPython))) {
        throw "Setup is required / 初回セットアップが必要です。`nSetup.batをダブルクリックしてください。`nPython: $pythonDownload"
    }
    $dependencyCheck = & $venvPython -c 'import PySide6.QtWidgets,pypdf,psutil,yaml' 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Required libraries are missing or cannot load / 必要なライブラリを読み込めません。Setup.batを再実行してください。64-bit CPythonとWindows環境をご確認ください。' }
    if ($Setup) {
        Write-Host 'Setup completed successfully / セットアップが完了しました。' -ForegroundColor Green
        Write-Host 'Double-click DosCoi Translation Studio.bat to start / 通常起動用batをダブルクリックしてください。'
        $wantShortcut = $CreateShortcut
        if ($Interactive -and -not $wantShortcut) { $wantShortcut = (Read-Host 'Create a desktop shortcut? [y/N] / デスクトップショートカットを作成しますか') -match '^[Yy]$' }
        if ($wantShortcut) { Write-DesktopShortcut }
        if ($SetupOnly) { exit 0 }
    }
    if ($Project -and -not [IO.Path]::IsPathRooted($Project)) { $Project = Join-Path $studioRoot $Project }
    if ($Desktop) {
        if (-not (Test-Path -LiteralPath $venvPythonw -PathType Leaf)) { throw 'pythonw.exe is missing / Setup.batを再実行してください。' }
        $folder = Join-Path $studioRoot ('private\launcher\' + [Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($folder)
        $ready = Join-Path $folder 'ready.json'; $failure = Join-Path $folder 'error.json'
        $nonce = [Guid]::NewGuid().ToString('N')
        $appArguments = @('-m','app.desktop','--ready-file',$ready,'--error-file',$failure,'--nonce',$nonce)
        if ($Project) { $appArguments += @('--project',$Project) }
        $argumentLine = ($appArguments | ForEach-Object { Quote-WindowsArgument $_ }) -join ' '
        # pythonw has no console. Normal is required so Windows shows the Qt GUI.
        $process = Start-Process -FilePath $venvPythonw -ArgumentList $argumentLine -WorkingDirectory $studioRoot -WindowStyle Normal -RedirectStandardOutput (Join-Path $folder 'stdout.log') -RedirectStandardError (Join-Path $folder 'stderr.log') -PassThru
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        do {
            if (Test-Path -LiteralPath $failure) {
                $errorData = Get-Content -LiteralPath $failure -Raw -Encoding UTF8 | ConvertFrom-Json
                throw "GUI startup failed / GUI起動に失敗しました。`n$($errorData.help)`nDiagnostics / 診断ログ: $folder"
            }
            if (Test-Path -LiteralPath $ready) {
                $readyData = Get-Content -LiteralPath $ready -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($readyData.nonce -eq $nonce) { exit 0 }
            }
            Start-Sleep -Milliseconds 200
        } while ([DateTime]::UtcNow -lt $deadline -and -not $process.HasExited)
        throw "GUI readiness was not confirmed / GUIの起動完了を確認できませんでした。`nDiagnostics / 診断ログ: $folder`nCheck the taskbar before retrying / 再起動前にタスクバーをご確認ください。"
    }
    if ($Cli) {
        if ($Project) { & $venvPython -m app.cli --project $Project @Arguments }
        else { & $venvPython -m app.cli @Arguments }
    } elseif ($Project) { & $venvPython -m app.gui.main $Project }
    else { & $venvPython -m app.gui.main }
    exit $LASTEXITCODE
} catch {
    Show-LaunchError $_.Exception.Message
    exit 1
} finally {
    if ($pushed) { Pop-Location }
}
