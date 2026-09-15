[CmdletBinding()]
param(
    [string]$WakePhrase = '',
    [ValidateRange(1, 30)]
    [int]$CommandWindowSeconds = 8,
    [ValidateRange(1, 30)]
    [int]$ConfirmWindowSeconds = 6,
    [ValidateRange(0.0, 1.0)]
    [double]$MinimumConfidence = 0.65,
    [switch]$SelfTest
)

# ASCII-only by design: Windows PowerShell 5.1 misreads BOM-less UTF-8 source.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-Text {
    param([Parameter(Mandatory)] [string]$Base64)
    [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($Base64))
}

function New-RecognitionGrammar {
    param([Parameter(Mandatory)] [string[]]$Phrases)
    $choices = New-Object System.Speech.Recognition.Choices
    $choices.Add($Phrases)
    $builder = New-Object System.Speech.Recognition.GrammarBuilder
    $builder.Append($choices)
    New-Object System.Speech.Recognition.Grammar($builder)
}

function Speak-XiaoXing {
    param([Parameter(Mandatory)] [string]$Text)
    Write-Host ('[XiaoXing] ' + $Text) -ForegroundColor Cyan
    $script:synth.Speak($Text)
}

function Get-Recognition {
    param(
        [Parameter(Mandatory)] $Grammar,
        [Parameter(Mandatory)] [TimeSpan]$Timeout
    )
    $script:recognizer.UnloadAllGrammars()
    $script:recognizer.LoadGrammar($Grammar)
    $script:recognizer.Recognize($Timeout)
}

try { Add-Type -AssemblyName System.Speech }
catch { throw 'Cannot load Windows System.Speech. Run this in an interactive Windows desktop session.' }

$tWakeDefault = Get-Text '5bCP5pif5bCP5pif'
$tReady = Get-Text '5bCP5pif5ZSk6YaS6aqM6K+B5bey5bCx57uq44CC5oiR5Zyo44CC'
$tPromptCommand = Get-Text '5oiR5Zyo44CC6K+36K+05oyH5Luk44CC'
$tNotHeard = Get-Text '5rKh5pyJ5ZCs5riF77yM6K+36YeN5paw5ZSk6YaS5oiR44CC'
$tConfirmPrefix = Get-Text '6K+356Gu6K6k77ya'
$tConfirmSuffix = Get-Text '44CC6K+36K+056Gu6K6k5oiW5Y+W5raI44CC'
$tNoConfirmation = Get-Text '5pyq5pS25Yiw56Gu6K6k77yM5bey5Y+W5raI44CC'
$tConfirmed = Get-Text '5bey56Gu6K6k44CC6aqM6K+B6ISa5pys5LiN5Lya5o6n5Yi26K6+5aSH77yb5Lqn5ZOB54mI5Lya5oqK5paH5pys5Lqk57uZIFByb2R1Y3QgQWdlbnTjgII='
$tCancelled = Get-Text '5bey5Y+W5raI44CC'
$tConfirm = Get-Text '56Gu6K6k'
$tCancel = Get-Text '5Y+W5raI'
$tNevermind = Get-Text '5LiN55So5LqG'
$tStarted = Get-Text '5bCP5pif5pys5Zyw5ZSk6YaS6aqM6K+B5bey5ZCv5Yqo44CC6K+36K+077yM5bCP5pif5bCP5pif44CC'
if ([string]::IsNullOrWhiteSpace($WakePhrase)) { $WakePhrase = $tWakeDefault }

$zhRecognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object { $_.Culture.Name -eq 'zh-CN' } | Select-Object -First 1
if ($null -eq $zhRecognizer) { throw 'No zh-CN Windows Speech Recognizer is installed.' }

$temporarySynth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$zhVoice = $temporarySynth.GetInstalledVoices() |
    Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'zh-CN' } | Select-Object -First 1
$temporarySynth.Dispose()
if ($null -eq $zhVoice) { throw 'No zh-CN Windows text-to-speech voice is installed.' }

$script:synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$script:synth.SelectVoice($zhVoice.VoiceInfo.Name)
$script:synth.Volume = 100
$script:synth.Rate = 0

if ($SelfTest) {
    try { Speak-XiaoXing $tReady } finally { $script:synth.Dispose() }
    exit 0
}

$script:recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::new($zhRecognizer)
try { $script:recognizer.SetInputToDefaultAudioDevice() }
catch { throw 'Cannot open the default microphone. Check Windows Sound input and microphone privacy permissions.' }

$wakeGrammar = New-RecognitionGrammar -Phrases @($WakePhrase)
$dictationGrammar = New-Object System.Speech.Recognition.DictationGrammar
$confirmationGrammar = New-RecognitionGrammar -Phrases @($tConfirm, $tCancel, $tNevermind)

Write-Host '=== XiaoXing local wake verification ===' -ForegroundColor Green
Write-Host ('Recognizer: {0}' -f $zhRecognizer.Description)
Write-Host ('Voice: {0}' -f $zhVoice.VoiceInfo.Name)
Write-Host ('Wake phrase: {0}; press Ctrl+C to stop.' -f $WakePhrase)
Speak-XiaoXing $tStarted

try {
    while ($true) {
        Write-Host '[waiting for wake phrase]'
        $wake = Get-Recognition -Grammar $wakeGrammar -Timeout ([TimeSpan]::FromMinutes(10))
        if ($null -eq $wake -or $wake.Confidence -lt $MinimumConfidence) { continue }
        Write-Host ('[wake] text={0} confidence={1:N2}' -f $wake.Text, $wake.Confidence) -ForegroundColor Yellow
        Speak-XiaoXing $tPromptCommand

        Write-Host ('[listening for command, {0}s max]' -f $CommandWindowSeconds)
        $command = Get-Recognition -Grammar $dictationGrammar -Timeout ([TimeSpan]::FromSeconds($CommandWindowSeconds))
        if ($null -eq $command -or [string]::IsNullOrWhiteSpace($command.Text)) {
            Speak-XiaoXing $tNotHeard
            continue
        }
        $pendingText = $command.Text.Trim()
        Write-Host ('[command] text={0} confidence={1:N2}' -f $pendingText, $command.Confidence) -ForegroundColor Yellow
        Speak-XiaoXing ($tConfirmPrefix + $pendingText + $tConfirmSuffix)

        $confirmation = Get-Recognition -Grammar $confirmationGrammar -Timeout ([TimeSpan]::FromSeconds($ConfirmWindowSeconds))
        if ($null -eq $confirmation) { Speak-XiaoXing $tNoConfirmation; continue }
        if ($confirmation.Text.Trim() -eq $tConfirm) { Speak-XiaoXing $tConfirmed }
        else { Speak-XiaoXing $tCancelled }
    }
} finally {
    if ($null -ne $script:recognizer) { $script:recognizer.Dispose() }
    if ($null -ne $script:synth) { $script:synth.Dispose() }
}
