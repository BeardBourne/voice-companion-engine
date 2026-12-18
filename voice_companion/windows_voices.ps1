param(
    [Parameter(Mandatory = $true)][ValidateSet('list', 'synthesize')][string]$Action,
    [string]$Voice = '',
    [double]$Rate = 1.0,
    [double]$Volume = 1.0,
    [string]$TextFile = '',
    [string]$WaveFile = ''
)

# Windows's own OneCore voices, through Windows.Media.SpeechSynthesis (WinRT), from Windows
# PowerShell 5.1. `list` prints the installed voices; `synthesize` writes one text file to a WAV
# file (16 kHz, 16-bit mono). See windows_voices.py.
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

if ($Action -eq 'list') {
    foreach ($v in [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices) {
        Write-Output ("VOICE|" + $v.DisplayName + "|" + $v.Language + "|" + $v.Gender)
    }
    $d = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::DefaultVoice
    if ($null -ne $d) {
        Write-Output ("DEFAULT|" + $d.DisplayName + "|" + $d.Language)
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $TextFile)) {
    [Console]::Error.WriteLine("the text file is not there: " + $TextFile)
    exit 2
}
$synth = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
$chosen = $null
foreach ($v in [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices) {
    if ($v.DisplayName -ieq $Voice -or $v.Id -ieq $Voice) {
        $chosen = $v
        break
    }
}
if ($null -eq $chosen) {
    [Console]::Error.WriteLine("no Windows voice is named " + $Voice)
    exit 2
}
$synth.Voice = $chosen
$synth.Options.SpeakingRate = [Math]::Max(0.5, [Math]::Min(6.0, $Rate))
$synth.Options.AudioVolume = [Math]::Max(0.0, [Math]::Min(1.0, $Volume))
$text = [System.IO.File]::ReadAllText($TextFile, [System.Text.Encoding]::UTF8)
$stream = Await ($synth.SynthesizeTextToStreamAsync($text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
$out = [System.IO.File]::Create($WaveFile)
try {
    $in.CopyTo($out)
} finally {
    $out.Close()
    $in.Close()
    $stream.Dispose()
    $synth.Dispose()
}
exit 0
