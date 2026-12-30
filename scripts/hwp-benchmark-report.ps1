# 비교 시험의 기록으로 보고서(JSON, CSV, HTML, Markdown)를 만든다. PC 를 움직이지 않고 모델도 부르지 않는다.
#   .\scripts\hwp-benchmark-report.ps1             실제 시험의 보고서
#   .\scripts\hwp-benchmark-report.ps1 -Mock       모의 시험의 보고서. 모델의 실력이 아니다
#   .\scripts\hwp-benchmark-report.ps1 -Publish    저장소의 docs\COMPUTER_USE_BENCHMARK_REPORT.md 와 CSV 도 바꾼다
#   -Open 을 붙이면 HTML 을 바로 연다. 기록을 다른 폴더에 남겼으면 -Logs hangul-2 처럼 적는다
param([switch]$Mock, [switch]$Publish, [switch]$Open, [ValidatePattern('^hangul[\w-]*$')][string]$Logs = 'hangul')
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
function Stop-Run([string]$why) { Write-Host $why -ForegroundColor Red; exit 1 }
if (-not (Test-Path $python)) { Stop-Run '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' }
$folder = Join-Path $root "demo\benchmark\logs\$Logs"
$more = @('--logs', $folder) + @(if ($Mock) { '--mock' }) + @(if ($Publish) { '--publish' })
& $python (Join-Path $root 'demo\benchmark\hangul_report.py') @more
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ($Open) { Start-Process (Join-Path $folder "$(if ($Mock) { 'report-mock' } else { 'report' })\report.html") }
exit 0
