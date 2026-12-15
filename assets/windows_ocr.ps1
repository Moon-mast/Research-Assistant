$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await($operation, [Type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$stream = $null; $bitmap = $null
try {
    # Keep the user's preferred recognizer as fallback, plus at most one
    # installed recognizer per supported script. Never request a download.
    $engines = [ordered]@{}
    $failure = 'Windows OCR 语言包不可用，请在 Windows 语言设置中安装中文或英文文字识别组件。'
    try {
        $profile = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        if ($null -ne $profile) { $engines[$profile.RecognizerLanguage.LanguageTag.Split('-')[0]] = $profile }
    } catch { $failure = $_.Exception.Message }
    foreach ($lang in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) {
        $code = $lang.LanguageTag.Split('-')[0]
        if ($code -notin 'en','zh' -or $engines.Contains($code)) { continue }
        try {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
            if ($null -ne $engine) { $engines[$code] = $engine }
        } catch { $failure = $_.Exception.Message }
    }
    if (!$engines.Count) { throw $failure }
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:HARNESS_OCR_IMAGE)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $candidates = @()
    foreach ($engine in $engines.Values) {
        try {
            $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $lines = [Collections.Generic.List[object]]::new()
            foreach ($line in $result.Lines) {
                $words = [Collections.Generic.List[object]]::new()
                foreach ($word in $line.Words) {
                    $box = $word.BoundingRect
                    $words.Add(@($word.Text, $box.X, $box.Width, $box.Height))
                }
                $lines.Add($words)
            }
            $candidates += @{language=$engine.RecognizerLanguage.LanguageTag; lines=$lines}
        } catch { $failure = $_.Exception.Message }
    }
    if (!$candidates.Count) { throw $failure }
    @{candidates=$candidates} | ConvertTo-Json -Depth 8 -Compress
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($null -ne $bitmap) { $bitmap.Dispose() }
    if ($null -ne $stream) { $stream.Dispose() }
}
