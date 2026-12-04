<#
.SYNOPSIS
    Read the text in one image with Windows' own OCR, as words with their boxes.

.DESCRIPTION
    Free and on this PC: the recogniser is the one Windows ships, here in
    Traditional Chinese (Hong Kong), so no model is called and nothing leaves
    the machine. `tools/read_threads_images.py` runs this and lays the words
    out into lines and cells.

    Writes one line per word to -Out, UTF-8:  x <TAB> y <TAB> w <TAB> h <TAB> text
    Written by this script and not piped back, because a console on a Chinese
    code page turns the characters into question marks on the way through.

.EXAMPLE
    .\tools\ocr_windows.ps1 -Path summary.webp -Out summary.tsv
#>
param(
    [Parameter(Mandatory)] [string] $Path,
    [Parameter(Mandatory)] [string] $Out,
    [string] $Lang = "zh-Hant-HK"
)
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

# WinRT answers with IAsyncOperation<T>; Windows PowerShell can only wait on a
# .NET Task, so each call goes through the generic AsTask<T>.
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, [Type] $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage(
    [Windows.Globalization.Language]::new($Lang))
if (-not $engine) {
    throw "no $Lang recogniser on this PC: Settings > Time & language > Language, add Chinese (Traditional, Hong Kong) with its OCR feature"
}

$file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Resolve-Path $Path).Path)) ([Windows.Storage.StorageFile])
$stream = Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Wait-Op ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()

$rows = foreach ($line in $result.Lines) {
    foreach ($w in $line.Words) {
        $r = $w.BoundingRect
        "{0}`t{1}`t{2}`t{3}`t{4}" -f [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, $w.Text
    }
}
[IO.File]::WriteAllLines($Out, [string[]] @($rows), (New-Object Text.UTF8Encoding $false))
