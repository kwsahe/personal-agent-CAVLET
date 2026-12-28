# 그림 속의 글을 읽는다. Windows 에 들어 있는 한국어 OCR 을 쓰므로 그림이 이 PC 밖으로 나가지 않는다.
#   ocr.ps1 <그림 폴더> <결과 파일>    결과는 한 줄에 하나: 파일 이름, 탭, 읽은 글
param([string]$folder, [string]$out)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$wait = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-For($job, $type) { $t = $wait.MakeGenericMethod($type).Invoke($null, @($job)); $null = $t.Wait(-1); $t.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
if (-not $engine) { throw '이 PC 에 한국어 OCR 이 없습니다. Windows 설정의 언어에서 한국어 광학 문자 인식을 더해 주세요.' }
$rows = foreach ($f in Get-ChildItem $folder -File | Sort-Object Name) {
    $file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $stream = Wait-For ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $read = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $stream.Dispose()
    "$($f.Name)`t$(($read.Lines | ForEach-Object { $_.Text }) -join ' / ')"
}
[IO.File]::WriteAllLines($out, [string[]]@($rows), (New-Object Text.UTF8Encoding $false))
