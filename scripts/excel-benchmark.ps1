# 같은 Excel 업무를 여러 모델에게 맡겨 견준다. 기본은 모의 시험이다. PC 를 움직이지 않고 모델도 부르지 않는다.
#   .\scripts\excel-benchmark.ps1                       모의 예비 시험. 절차와 기록과 비용 계산만 본다
#   .\scripts\excel-benchmark.ps1 -Check                실제 시험의 준비 상태만 본다
#   .\scripts\excel-benchmark.ps1 -Drive                단계 A. 모델 없이 실제 Excel 로 제어 기능 18가지를 본다 (4분쯤, 비용 없음)
#   .\scripts\excel-benchmark.ps1 -Real -Budget 1       단계 B. 축소 자료로 하는 예비 시험. -Budget 은 Excel 비교에 지금까지 쓴 돈을 더한 상한(달러)이다
#   .\scripts\excel-benchmark.ps1 -Real -Set 본시험 -Budget 1.5    단계 C. 1,200건으로 하는 독립 과제 여덟 개
#   .\scripts\excel-benchmark.ps1 -Real -Set 연속 -Budget 1.5      앞 과제에서 저장한 자기 파일로 이어 가는 업무
#   -Cases E1,E2A     묶음 대신 과제를 골라서 한다        -Models k-exaone,claude-haiku-5-5   로 줄일 수 있다
#   -Film             화면을 녹화한다. 원본은 demo\youtube\exaone-vs-claude\raw 에 남고 Git 에 올리지 않는다
#   -ReleaseStop      앞에서 누른 비상 정지를 풀고 이어서 한다. 누른 까닭을 확인한 뒤에만 쓴다
#   -Logs excel-2     기록을 새 폴더에 남긴다. 앱 코드를 고친 뒤에는 앞의 기록과 섞을 수 없어 이렇게 한다
#   -Report           기록으로 보고서만 만든다. 실제 시험의 보고서는 -Real 을 함께 적는다. -Open 을 붙이면 바로 연다
param(
    [switch]$Check,
    [switch]$Drive,
    [switch]$Real,
    [switch]$Film,
    [switch]$Report,
    [switch]$Publish,
    [switch]$Open,
    [switch]$ReleaseStop,
    [ValidateSet('예비', '본시험', '연속')][string]$Set = '예비',
    [string[]]$Cases = @(),
    [string[]]$Models = @('k-exaone', 'claude-haiku-5-5', 'claude-sonnet-5-6'),
    [int]$Takes = 1,
    [double]$Budget = 0,
    [ValidatePattern('^excel[\w-]*$')][string]$Logs = 'excel'
)
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
function Stop-Run([string]$why) { Write-Host $why -ForegroundColor Red; exit 1 }
if (-not (Test-Path $python)) { Stop-Run '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' }
$bench = Join-Path $root 'demo\benchmark'
$folder = Join-Path $bench "logs\$Logs"
function Confirm-Hands([string]$what) {
    Write-Host "`n$what" -ForegroundColor Yellow
    Write-Host '실제 마우스와 키보드가 움직입니다. 끝날 때까지 PC 에서 손을 떼 주세요. 멈추려면 Ctrl+Alt+F10 을 누르세요.'
    Write-Host '시험하는 동안 클립보드에 복사해 둔 것은 사라집니다.'
    return (Read-Host '시작하려면 예 라고 적고 Enter') -eq '예'
}
if ($Film -and -not $Real) { Stop-Run '-Film 은 -Real 과 함께 써 주세요. 모의 시험에는 녹화할 화면이 없습니다.' }
if ($Report) {
    & $python (Join-Path $bench 'xl_report.py') --logs $folder @(if (-not $Real) { '--mock' }) @(if ($Publish) { '--publish' })
    if ($LASTEXITCODE -eq 0 -and $Open) { Start-Process (Join-Path $folder "$(if ($Real) { 'report' } else { 'report-mock' })\report.html") }
    exit $LASTEXITCODE
}
if ($Check -or $Drive -or $Real) {
    & $python (Join-Path $bench 'stage.py') excel @(if ($Film) { '--film' })
    if ($Check -or $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($Drive) {
    if (-not (Confirm-Hands '모델 없이 Excel 의 제어 기능 18가지를 차례로 해 봅니다. 4분쯤 걸리고 비용은 없습니다.')) { Write-Host '시작하지 않았습니다.'; exit 1 }
    & $python (Join-Path $bench 'xl_drive.py')
    exit $LASTEXITCODE
}

$group = @{ '예비' = '엑셀예비'; '본시험' = '엑셀'; '연속' = '엑셀연속' }[$Set]
$Cases, $Models = @($Cases -split ',' | Where-Object { $_ }), @($Models -split ',')  # powershell -File 은 E1,E2A 를 한 덩어리로 넘긴다
if (-not $Cases) { $Cases = @($group) }
$more = @($Cases) + @('--takes', "$Takes", '--logs', $folder)
foreach ($m in $Models) { $more += '--model', $m }
if ($Real) {
    $paid = @($Models | Where-Object { $_ -ne 'k-exaone' })
    if ($paid -and $Budget -le 0) { Stop-Run "유료 모델이 있습니다($($paid -join ', ')). -Budget 1 처럼 상한을 달러로 적어 주세요." }
    $said = "모델 $($Models.Count)개에게 시험 $($Cases -join ', ')을(를) $Takes 회차까지 맡깁니다."
    if ($paid) { $said += " 돈이 드는 모델: $($paid -join ', '). Excel 비교에 쓴 돈의 합이 `$$Budget 을 넘을 수 있으면 멈춥니다." }
    if ($Film) { $said += ' 작업 표시줄을 뺀 화면 전체를 녹화합니다.' }
    if (-not (Confirm-Hands $said)) { Write-Host '시작하지 않았습니다.'; exit 1 }
    $more += '--live', '--allow-mouse', '--budget', $Budget.ToString([Globalization.CultureInfo]::InvariantCulture)
    if ($Film) { $more += '--film' }
    if ($ReleaseStop) { $more += '--release-stop' }
}
& $python (Join-Path $bench 'run.py') @more
$code = $LASTEXITCODE
if ($code -eq 0) {
    $next = "scripts\excel-benchmark.ps1 -Report$(if ($Real) { ' -Real' })$(if ($Logs -ne 'excel') { " -Logs $Logs" })"
    Write-Host "`n기록을 남겼습니다. $next 로 보고서를 만듭니다." -ForegroundColor Green
} else {
    Write-Host "`n끝까지 하지 못했습니다. 마친 시험은 남아 있고, 같은 명령을 다시 치면 남은 것부터 이어 갑니다." -ForegroundColor Yellow
}
exit $code
