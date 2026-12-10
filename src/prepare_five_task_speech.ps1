$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'five_task_speech_manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$targetDir = Join-Path $PSScriptRoot 'five_task_speech'
[System.IO.Directory]::CreateDirectory($targetDir) | Out-Null
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $speaker.SelectVoice($manifest.voice)
    $speaker.Rate = 0
    foreach ($utterance in $manifest.utterances) {
        $path = Join-Path $targetDir ($utterance.id + '.wav')
        if (Test-Path -LiteralPath $path) { continue }
        $speaker.SetOutputToWaveFile($path)
        $speaker.Speak($utterance.text)
        $speaker.SetOutputToNull()
        Write-Output ($utterance.id + ' saved')
    }
} finally { $speaker.Dispose() }
