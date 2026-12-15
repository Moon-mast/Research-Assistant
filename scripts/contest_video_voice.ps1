$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$w=Join-Path (Split-Path $PSScriptRoot) 'build\contest-video-1215'
New-Item -ItemType Directory -Force -Path $w | Out-Null
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Huihui Desktop')
$s.Rate=2
try {
 foreach($line in (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'contest_video_story.txt') -Encoding UTF8)) {
  if (!$line -or $line.StartsWith('#')) {continue}
  $row=$line.Split('|'); if ($row.Length -ne 4 -or $row[0] -notmatch '^[a-z0-9]+$') {throw $line}
  $s.SetOutputToWaveFile((Join-Path $w ($row[0]+'.wav')))
  $s.Speak($row[3].Replace(' P100',(' '+[char]80+[char]0x4e00+[char]0x767e)))
  $s.SetOutputToNull()
 }
} finally { $s.Dispose() }
