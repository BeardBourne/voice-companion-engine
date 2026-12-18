# Install Voice Companion for your user on Windows, or remove it again.
#
#   .\install.ps1                  install
#   .\install.ps1 -AddToPath       install and add %VC_HOME%\bin to your user PATH
#   .\install.ps1 -Uninstall       remove what this script installed
#   .\install.ps1 -Uninstall -KeepData
#                                  remove it but keep your settings, voices and Python runtime
#
# It copies the engine to %VC_HOME%\engine, brings its own Python (the pinned
# RUNTIME["windows"] runtime the engines use, checked by its size and SHA-256)
# into %VC_HOME%\python, and writes the shared `vc` command at
# %VC_HOME%\bin\vc.cmd with state.ensure_cli_shim(). It needs no administrator
# rights, changes no setting of your PC, adds nothing to your PATH unless
# -AddToPath is given, and makes no sound. Set VC_HOME to use another folder;
# the default is %USERPROFILE%\.voice-companion.
#
# Windows PowerShell 5.1 or newer is required. The download uses the built-in
# tar.exe to unpack the runtime archive. If Windows says running scripts is
# disabled, start it without changing a setting:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding -ArgumentList $false } catch { }

# Windows PowerShell started from PowerShell 7 can inherit a module path with only PowerShell 7's
# modules. Make sure its own module folder comes first, so Add-Type and the other built-in cmdlets
# the script uses are the Windows PowerShell ones.
$ownModules = Join-Path $PSHOME "Modules"
if ((Test-Path -LiteralPath $ownModules) -and (($env:PSModulePath -split ';') -notcontains $ownModules)) {
    $env:PSModulePath = $ownModules + ';' + $env:PSModulePath
}

# The same runtime voice_companion/engines/install.py pins for Windows. A test
# checks that these constants stay equal to RUNTIME["windows"] there.
$RuntimeVersion = "3.12.16"
$RuntimeBase = "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
$RuntimeFile = "cpython-3.12.16+20261110-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
$RuntimeSha256 = "355ee61b8207b91574491b1c6dc9b0ebb4408fc56bfafe498f3ef439314b52dc"
$RuntimeSize = 22365213

# Tells Explorer and other running programs that the user's environment changed, so that a
# terminal opened from the desktop gets the new PATH without signing out.
$BroadcastSource = @'
using System;
using System.Runtime.InteropServices;
public static class VoiceCompanionEnvironment {
    [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, IntPtr wParam, string lParam,
                                                   uint fuFlags, uint uTimeout, out IntPtr lpdwResult);
}
'@

$Usage = @'
Install Voice Companion for your user, or remove it again.

  .\install.ps1                  install
  .\install.ps1 -AddToPath       install and add %VC_HOME%\bin to your user PATH
  .\install.ps1 -Uninstall       remove what this script installed
  .\install.ps1 -Uninstall -KeepData
                                 remove it but keep your settings, voices and Python runtime

It copies the engine to %VC_HOME%\engine, brings its own Python runtime into
%VC_HOME%\python and writes the `vc` command at %VC_HOME%\bin\vc.cmd. It needs
no administrator rights, changes no setting of your PC, adds nothing to your
PATH unless -AddToPath is given, and makes no sound. Set VC_HOME to use another
folder; the default is %USERPROFILE%\.voice-companion.

If Windows will not run a script, start it without changing a setting:
  powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
'@

function Write-Line([string]$Text) {
    [Console]::Out.WriteLine($Text)
}

function Fail([string]$Message) {
    [Console]::Error.WriteLine($Message)
    exit 1
}

function Show-Usage([bool]$ToError = $false) {
    if ($ToError) {
        [Console]::Error.WriteLine($Usage)
    } else {
        [Console]::Out.WriteLine($Usage)
    }
}

$Uninstall = $false
$KeepData = $false
$AddToPath = $false
$Help = $false
foreach ($argument in $args) {
    switch -Regex ("$argument") {
        '^(?i)--?uninstall$' { $Uninstall = $true }
        '^(?i)--?keepdata$' { $KeepData = $true }
        '^(?i)--?addtopath$' { $AddToPath = $true }
        '^(?i)--?help$|^-h$|^-\?$' { $Help = $true }
        default {
            [Console]::Error.WriteLine("Unknown option: $argument")
            [Console]::Error.WriteLine("")
            Show-Usage $true
            exit 2
        }
    }
}
if ($Help) {
    Show-Usage
    exit 0
}

if ($env:VC_HOME) {
    $HomeDir = $env:VC_HOME
} else {
    if (-not $env:USERPROFILE) { Fail "Neither VC_HOME nor USERPROFILE is set." }
    $HomeDir = Join-Path $env:USERPROFILE ".voice-companion"
}
$HomeDir = [System.IO.Path]::GetFullPath($HomeDir).TrimEnd('\')
if ($HomeDir -match '^[A-Za-z]:$') { $HomeDir = $HomeDir + '\' }
$env:VC_HOME = $HomeDir
$Engine = Join-Path $HomeDir "engine"
$PythonDir = Join-Path $HomeDir "python"
$BinDir = Join-Path $HomeDir "bin"
$Source = [System.IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')

function Get-UserPath {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $false)
    if ($null -eq $key) { return @{ Text = ""; Kind = [Microsoft.Win32.RegistryValueKind]::String } }
    try {
        $text = $key.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $kind = [Microsoft.Win32.RegistryValueKind]::String
        try { $kind = $key.GetValueKind("Path") } catch { }
        if ($null -eq $text) { $text = "" }
        return @{ Text = [string]$text; Kind = $kind }
    } finally {
        $key.Close()
    }
}

function Set-UserPath([string]$Text, $Kind) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("Environment")
    try {
        if ($Kind -eq [Microsoft.Win32.RegistryValueKind]::ExpandString) {
            $key.SetValue("Path", $Text, [Microsoft.Win32.RegistryValueKind]::ExpandString)
        } else {
            $key.SetValue("Path", $Text, [Microsoft.Win32.RegistryValueKind]::String)
        }
    } finally {
        $key.Close()
    }
}

function Test-PathEntry([string]$Text, [string]$Folder) {
    $wanted = $Folder.Trim().Trim('"').TrimEnd('\')
    foreach ($entry in ($Text -split ';')) {
        if ($entry.Trim().Trim('"').TrimEnd('\') -ieq $wanted) { return $true }
    }
    return $false
}

function Add-UserPath([string]$Folder) {
    $current = Get-UserPath
    if (Test-PathEntry $current.Text $Folder) { return $false }
    $text = $current.Text
    if ($text.Length -gt 0 -and -not $text.EndsWith(';')) { $text = $text + ';' }
    Set-UserPath ($text + $Folder) $current.Kind
    Send-EnvironmentChanged
    return $true
}

function Remove-UserPath([string]$Folder) {
    $current = Get-UserPath
    if (-not (Test-PathEntry $current.Text $Folder)) { return $false }
    $wanted = $Folder.Trim().Trim('"').TrimEnd('\')
    $kept = @()
    foreach ($entry in ($current.Text -split ';')) {
        if ($entry.Trim().Trim('"').TrimEnd('\') -ieq $wanted) { continue }
        if ($entry -eq '') { continue }
        $kept += $entry
    }
    Set-UserPath ($kept -join ';') $current.Kind
    Send-EnvironmentChanged
    return $true
}

# A process started by Explorer after this message sees the new user PATH. Best effort: the value is
# already saved, so a desktop that does not answer only means the new terminal has to be opened after
# signing out (or a terminal started from this one).
function Send-EnvironmentChanged {
    try {
        if (-not ("VoiceCompanionEnvironment" -as [type])) {
            Add-Type -TypeDefinition $BroadcastSource -Language CSharp
        }
        $result = [IntPtr]::Zero
        [VoiceCompanionEnvironment]::SendMessageTimeout([IntPtr]0xffff, 0x1a, [IntPtr]::Zero, "Environment", 2, 5000,
                                                        [ref]$result) | Out-Null
    } catch { }
}

function Test-Python([string]$PythonExe) {
    try {
        $answer = & $PythonExe -E -B -c "import sys; print(sys.version_info >= (3, 8))" 2>$null
        return (([string]::Join("`n", [string[]]$answer)).Trim() -eq "True")
    } catch {
        return $false
    }
}

function Get-Sha256([string]$Path) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($Path)
        try {
            $bytes = $sha.ComputeHash($stream)
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes).Replace('-', '')).ToLowerInvariant()
}

function Get-Tar {
    $tar = Join-Path $env:SystemRoot "System32\tar.exe"
    if (Test-Path -LiteralPath $tar -PathType Leaf) { return $tar }
    $found = @(Get-Command tar.exe -ErrorAction SilentlyContinue)
    if ($found.Count -eq 0) { Fail "The tar program was not found on this PC; it is part of Windows 10 and newer." }
    return $found[0].Source
}

function Get-RuntimeArchive([string]$StageRoot) {
    $archive = Join-Path $StageRoot $RuntimeFile
    $url = $RuntimeBase + $RuntimeFile.Replace('+', '%2B')
    Write-Line "Downloading the Python $RuntimeVersion runtime (about 22 MB) from github.com ..."
    try {
        try {
            [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor [System.Net.SecurityProtocolType]::Tls12
        } catch { }
        $web = New-Object System.Net.WebClient
        $web.Headers.Add("User-Agent", "voice-companion-setup")
        try {
            $web.DownloadFile($url, $archive)
        } finally {
            $web.Dispose()
        }
    } catch {
        Fail "Could not download ${url}: $($_.Exception.Message)"
    }
    if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
        Fail "Could not download ${url}: the file was not saved."
    }
    $size = (Get-Item -LiteralPath $archive).Length
    if ($size -ne $RuntimeSize) {
        Fail "The download of ${url} is not the expected file ($size bytes, expected $RuntimeSize). Nothing was installed."
    }
    $hash = Get-Sha256 $archive
    if ($hash -ne $RuntimeSha256.ToLowerInvariant()) {
        Fail "The download of ${url} is not the expected file (SHA-256 $($hash.Substring(0, 16))...). Nothing was installed."
    }
    return $archive
}

function Install-VoiceCompanion {
    if (-not (Test-Path -LiteralPath (Join-Path $Source "voice_companion\state.py") -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $Source "bin\vc.cmd") -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $Source "native") -PathType Container)) {
        Fail "Run this script from the Voice Companion folder, next to voice_companion/ and bin/."
    }
    if ($Source -ieq $Engine) {
        Fail "This is the installed copy. Run install.ps1 from the folder you downloaded."
    }
    if ($Source -ieq $HomeDir) {
        Fail "VC_HOME must be a folder of its own, not the folder you downloaded."
    }
    $homeCheck = [System.IO.Path]::GetFullPath($HomeDir).TrimEnd('\')
    $userCheck = ""
    if ($env:USERPROFILE) { $userCheck = [System.IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\') }
    if ($homeCheck -eq "" -or $homeCheck -match '^[A-Za-z]:$' -or ($userCheck -and $homeCheck -ieq $userCheck)) {
        Fail "VC_HOME must be a folder of its own: $HomeDir"
    }
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
    if ($arch -notin @("AMD64", "x86_64")) {
        Fail "Voice Companion for Windows needs 64-bit x86 Windows so far; this PC is $arch."
    }
    if ((Test-Path -LiteralPath $Engine) -and -not (Test-Path -LiteralPath (Join-Path $Engine "voice_companion\state.py") -PathType Leaf)) {
        Fail "Refusing to replace $Engine, which is not a Voice Companion copy."
    }

    if (-not (Test-Path -LiteralPath $HomeDir)) {
        New-Item -ItemType Directory -Path $HomeDir -Force | Out-Null
    }
    $stageRoot = Join-Path $HomeDir ".install"
    $stageEngine = Join-Path $HomeDir "engine.new"
    $oldEngine = Join-Path $HomeDir "engine.old"
    $oldPython = Join-Path $HomeDir "python.old"
    $version = ""
    try {
        if (Test-Path -LiteralPath $stageRoot) { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null
        if (Test-Path -LiteralPath $stageEngine) { Remove-Item -LiteralPath $stageEngine -Recurse -Force -ErrorAction SilentlyContinue }

        $python = Join-Path $PythonDir "python.exe"
        $reuse = (Test-Path -LiteralPath $python -PathType Leaf) -and (Test-Python $python)
        if ($reuse) {
            Write-Line "Using the Python already in $PythonDir."
        } else {
            $archive = Get-RuntimeArchive $stageRoot
            $extract = Join-Path $stageRoot "unpacked"
            New-Item -ItemType Directory -Path $extract -Force | Out-Null
            $tar = Get-Tar
            # bsdtar on Windows opens paths with the ANSI code page, so an absolute archive path under
            # a VC_HOME with Japanese characters (or other characters that code page lacks) cannot be
            # opened. Run it from the staging folder with ASCII relative names; those it can open.
            Push-Location -LiteralPath $stageRoot
            try {
                $previous = $ErrorActionPreference
                $ErrorActionPreference = "Continue"
                & $tar -xzf $RuntimeFile -C "unpacked"
                $code = $LASTEXITCODE
                $ErrorActionPreference = $previous
            } finally {
                Pop-Location
            }
            if ($code -ne 0) {
                Fail "The Python runtime archive could not be unpacked (tar exited with $code). Nothing was installed."
            }
            $unpackedPython = Join-Path $extract "python\python.exe"
            if (-not (Test-Path -LiteralPath $unpackedPython -PathType Leaf)) {
                Fail "The Python runtime did not unpack as expected. Nothing was installed."
            }
            if (-not (Test-Python $unpackedPython)) {
                Fail "The unpacked Python runtime did not run. Nothing was installed."
            }
        }

        # Copy the engine the way install.sh does: only what runs, never tests, docs or caches.
        New-Item -ItemType Directory -Path $stageEngine -Force | Out-Null
        foreach ($item in @("voice_companion", "bin", "native", "LICENSE")) {
            $from = Join-Path $Source $item
            if (-not (Test-Path -LiteralPath $from)) {
                Fail "The Voice Companion folder is missing $item; run install.ps1 from the folder you downloaded."
            }
            Copy-Item -LiteralPath $from -Destination $stageEngine -Recurse -Force
        }
        Get-ChildItem -LiteralPath $stageEngine -Recurse -Force | Where-Object { $_.PSIsContainer -and $_.Name -eq "__pycache__" } |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem -LiteralPath $stageEngine -Recurse -Force -File | Where-Object {
            $_.Extension -in ".pyc", ".pyo" -or $_.Name -eq ".DS_Store"
        } | Remove-Item -Force -ErrorAction SilentlyContinue
        if (-not (Test-Path -LiteralPath (Join-Path $stageEngine "voice_companion\state.py") -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $stageEngine "bin\vc.cmd") -PathType Leaf)) {
            Fail "Copying the engine failed."
        }

        if (-not $reuse) {
            if (Test-Path -LiteralPath $PythonDir) {
                if (Test-Path -LiteralPath $oldPython) { Remove-Item -LiteralPath $oldPython -Recurse -Force -ErrorAction SilentlyContinue }
                Move-Item -LiteralPath $PythonDir -Destination $oldPython -Force
            }
            Move-Item -LiteralPath (Join-Path $extract "python") -Destination $PythonDir
            if (Test-Path -LiteralPath $oldPython) { Remove-Item -LiteralPath $oldPython -Recurse -Force -ErrorAction SilentlyContinue }
        }

        $hadEngine = Test-Path -LiteralPath (Join-Path $Engine "voice_companion\state.py") -PathType Leaf
        if ($hadEngine) {
            # An update: what runs the old code finishes its reading and leaves; the next reading
            # starts on the new code. Helpers of other copies stay.
            $oldVc = Join-Path $Engine "bin\vc.cmd"
            if (Test-Path -LiteralPath $oldVc -PathType Leaf) {
                try { & $oldVc helpers retire --root $Engine 2>$null | Out-Null } catch { }
            }
            if (Test-Path -LiteralPath $oldEngine) { Remove-Item -LiteralPath $oldEngine -Recurse -Force -ErrorAction SilentlyContinue }
            Move-Item -LiteralPath $Engine -Destination $oldEngine
        }
        Move-Item -LiteralPath $stageEngine -Destination $Engine
        if (Test-Path -LiteralPath $oldEngine) { Remove-Item -LiteralPath $oldEngine -Recurse -Force -ErrorAction SilentlyContinue }

        $env:VC_HOME = $HomeDir
        & $python -E -B -c "import sys; sys.path.insert(0, sys.argv[1]); from voice_companion import state; state.ensure_cli_shim()" $Engine
        if ($LASTEXITCODE -ne 0) { Fail "Could not write the vc command in $BinDir." }
        $versionOut = & $python -E -B -c "import sys; sys.path.insert(0, sys.argv[1]); import voice_companion; print(voice_companion.__version__)" $Engine
        if ($LASTEXITCODE -ne 0) { Fail "Voice Companion was copied, but its version could not be read." }
        $version = ([string]::Join("`n", [string[]]$versionOut)).Trim()
    } catch {
        if ((Test-Path -LiteralPath $oldPython) -and -not (Test-Path -LiteralPath $PythonDir)) {
            try { Move-Item -LiteralPath $oldPython -Destination $PythonDir -Force } catch { }
        }
        Fail "Installation failed: $($_.Exception.Message)"
    } finally {
        if (Test-Path -LiteralPath $stageRoot) { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path -LiteralPath $stageEngine) { Remove-Item -LiteralPath $stageEngine -Recurse -Force -ErrorAction SilentlyContinue }
    }

    $vc = Join-Path $BinDir "vc.cmd"
    Write-Line "Installed Voice Companion $version in $Engine."
    Write-Line "The command is $vc. Try: $vc help"
    Write-Line ""
    if ($AddToPath) {
        if (Add-UserPath $BinDir) {
            Write-Line "Added $BinDir to your user PATH. Open a new terminal to type vc."
        } else {
            Write-Line "$BinDir is already on your user PATH. Open a new terminal to type vc."
        }
    } else {
        Write-Line "To type just vc, add this folder to your user PATH, or run this script again with -AddToPath:"
        Write-Line "  $BinDir"
    }
    Write-Line "For this terminal only:"
    Write-Line "  `$env:Path = `"$BinDir;`$env:Path`""
    Write-Line ""
    Write-Line "Windows's own voices read without setup. For a neural voice:"
    Write-Line "  $vc setup piper"
    Write-Line "To remove it again: .\install.ps1 -Uninstall"
}

function Get-PluginFolder {
    $record = Join-Path $HomeDir "plugin-root"
    if (-not (Test-Path -LiteralPath $record -PathType Leaf)) { return $null }
    try {
        $folder = ([System.IO.File]::ReadAllText($record, [System.Text.Encoding]::UTF8)).Trim()
    } catch {
        return $null
    }
    if ($folder -and (Test-Path -LiteralPath (Join-Path $folder "bin\vc.cmd") -PathType Leaf)) { return $folder }
    return $null
}

function Uninstall-VoiceCompanion {
    if (-not (Test-Path -LiteralPath (Join-Path $Engine "voice_companion\state.py") -PathType Leaf)) {
        Write-Line "No standalone Voice Companion is installed in $HomeDir."
        return
    }
    $homePath = [System.IO.Path]::GetFullPath($HomeDir).TrimEnd('\')
    $userProfile = ""
    if ($env:USERPROFILE) { $userProfile = [System.IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\') }
    if ($homePath -eq "" -or $homePath -match '^[A-Za-z]:$' -or ($userProfile -and $homePath -ieq $userProfile) -or ($Source -and $homePath -ieq $Source)) {
        Fail "Refusing to remove $HomeDir."
    }
    $plugin = Get-PluginFolder
    $vc = Join-Path $Engine "bin\vc.cmd"

    # What runs stops, so nothing is left running from files that go. While a plugin's copy is there, only what
    # runs this copy stops. With none, everything that runs stops, whichever copy started it.
    if ($plugin) {
        try { & $vc helpers stop --root $Engine 2>$null | Out-Null } catch { }
    } else {
        if (Test-Path -LiteralPath $vc -PathType Leaf) {
            try { & $vc helpers stop } catch { }
        }
    }
    try {
        foreach ($path in @($Engine, "$Engine.new", "$Engine.old")) {
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        }
    } catch {
        Fail "Voice Companion could not be removed completely: $($_.Exception.Message)"
    }

    if ($plugin) {
        Write-Line "Removed the standalone reader from $HomeDir."
        Write-Line "A plugin that carries its own copy of Voice Companion still uses that folder, in $plugin."
        Write-Line "So the ``vc`` command stays and is answered by that copy, and your settings and downloads stay too."
        return
    }

    if (Remove-UserPath $BinDir) {
        Write-Line "Removed $BinDir from your user PATH."
    }
    if ($KeepData) {
        try {
            foreach ($entry in @(Get-ChildItem -LiteralPath $HomeDir -Force)) {
                if ($entry.Name -in @("config.json", "venv", "engines", "python")) { continue }
                Remove-Item -LiteralPath $entry.FullName -Recurse -Force
            }
        } catch {
            Fail "Voice Companion could not be removed completely: $($_.Exception.Message)"
        }
        Write-Line "Removed Voice Companion. Kept $HomeDir\config.json, any voices in $HomeDir\engines and the Python runtime in $HomeDir\python."
        Write-Line "Delete that folder when you do not need them."
    } else {
        try {
            Remove-Item -LiteralPath $HomeDir -Recurse -Force
        } catch {
            Fail "Voice Companion could not be removed completely: $($_.Exception.Message)"
        }
        Write-Line "Removed Voice Companion and $HomeDir, with your settings and any voices you downloaded."
    }
    Write-Line "No setting of your machine was changed, keyboard shortcuts included."
}

if ($Uninstall) {
    Uninstall-VoiceCompanion
} else {
    Install-VoiceCompanion
}
exit 0
