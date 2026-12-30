# 같은 한글 작업을 여러 모델에게 맡겨 견준다. 기본은 모의 시험이다. PC 를 움직이지 않고 모델도 부르지 않는다.
#   .\scripts\hwp-benchmark.ps1                       모의 시험. 절차와 기록과 비용 계산만 본다
#   .\scripts\hwp-benchmark.ps1 -Check                실제 시험의 준비 상태만 본다
#   .\scripts\hwp-benchmark.ps1 -Base                 K2B(모두 같은 문서를 고치는 시험)의 기준 문서를 실제 한글로 만든다 (모델은 부르지 않는다)
#   .\scripts\hwp-benchmark.ps1 -Real -Budget 1       실제 시험 한 회차. -Budget 은 한글 비교에 지금까지 쓴 돈을 더한 상한(달러)이다.
#                                                     작업 하나의 한도(Haiku $0.05, Sonnet $0.50)가 남아 있어야 다음 시험을 시작한다
#   .\scripts\hwp-benchmark.ps1 -Real -Takes 3 -Budget 1.5    3회차까지. 이미 마친 시험은 다시 하지 않고 남은 것부터 이어 간다
#   -Cases K1,K2,K3   -Models k-exaone,claude-haiku-5-5   로 줄일 수 있다
#   -ReleaseStop      앞에서 누른 비상 정지를 풀고 이어서 한다. 누른 까닭을 확인한 뒤에만 쓴다
#   -Logs hangul-2    기록을 새 폴더에 남긴다. 앱 코드를 고친 뒤에는 앞의 기록과 섞을 수 없어 이렇게 한다
param(
    [switch]$Check,
    [switch]$Base,
    [switch]$Real,
    [switch]$Film,
    [switch]$ReleaseStop,
    [string[]]$Cases = @('K1', 'K2'),
    [string[]]$Models = @('k-exaone', 'claude-haiku-5-5', 'claude-sonnet-5-6'),
    [int]$Takes = 1,
    [double]$Budget = 0,
    [ValidatePattern('^hangul[\w-]*$')][string]$Logs = 'hangul'
)
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
function Stop-Run([string]$why) { Write-Host $why -ForegroundColor Red; exit 1 }
if (-not (Test-Path $python)) { Stop-Run '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' }
$bench = Join-Path $root 'demo\benchmark\run.py'
$hancom = Join-Path $root 'demo\youtube\hancom'
$folder = Join-Path $root "demo\benchmark\logs\$Logs"
function Confirm-Hands([string]$what) {
    Write-Host "`n$what" -ForegroundColor Yellow
    Write-Host '실제 마우스와 키보드가 움직입니다. 끝날 때까지 PC 에서 손을 떼 주세요. 멈추려면 Ctrl+Alt+F10 을 누르세요.'
    return (Read-Host '시작하려면 예 라고 적고 Enter') -eq '예'
}
if ($Film -and -not $Real) { Stop-Run '-Film 은 -Real 과 함께 써 주세요. 모의 시험에는 녹화할 화면이 없습니다.' }

if ($Check -or $Base -or $Real) {
    & $python (Join-Path $hancom 'steps.py') check
    if ($Check -or $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($Base) {
    $paper = Join-Path $folder 'base\AI교육_행사기획안.hwpx'
    if (Test-Path $paper) { Stop-Run "기준 문서가 이미 있습니다. 시험 사이에 바뀌면 안 되므로 덮어쓰지 않습니다: $paper" }
    if (-not (Confirm-Hands '기준 문서 하나를 한글로 만듭니다. 3분쯤 걸리고 비용은 없습니다.')) { Write-Host '시작하지 않았습니다.'; exit 1 }
    & $python (Join-Path $hancom 'drive.py') --base $paper
    exit $LASTEXITCODE
}

$Cases, $Models = @($Cases -split ','), @($Models -split ',')  # powershell -File 은 K1,K2 를 한 덩어리로 넘긴다
$more = @($Cases) + @('--takes', "$Takes", '--logs', $folder)
foreach ($m in $Models) { $more += '--model', $m }
if ($Real) {
    $paid = @($Models | Where-Object { $_ -ne 'k-exaone' })
    if ($paid -and $Budget -le 0) { Stop-Run "유료 모델이 있습니다($($paid -join ', ')). -Budget 1 처럼 상한을 달러로 적어 주세요." }
    $said = "모델 $($Models.Count)개에게 시험 $($Cases -join ', ')을(를) $Takes 회차까지 맡깁니다."
    if ($paid) { $said += " 돈이 드는 모델: $($paid -join ', '). 한글 비교에 쓴 돈의 합이 `$$Budget 을 넘을 수 있으면 멈춥니다." }
    if ($Film) { $said += ' 화면 왼쪽 위(1920x1440)를 녹화합니다.' }
    if (-not (Confirm-Hands $said)) { Write-Host '시작하지 않았습니다.'; exit 1 }
    $more += '--live', '--allow-mouse', '--budget', $Budget.ToString([Globalization.CultureInfo]::InvariantCulture)
    if ($Film) { $more += '--film' }
    if ($ReleaseStop) { $more += '--release-stop' }
}
& $python $bench @more
$code = $LASTEXITCODE
if ($code -eq 0) {
    $next = "scripts\hwp-benchmark-report.ps1$(if (-not $Real) { ' -Mock' })$(if ($Logs -ne 'hangul') { " -Logs $Logs" })"
    Write-Host "`n기록을 남겼습니다. $next 로 보고서를 만듭니다." -ForegroundColor Green
} else {
    Write-Host "`n끝까지 하지 못했습니다. 마친 시험은 남아 있고, 같은 명령을 다시 치면 남은 것부터 이어 갑니다." -ForegroundColor Yellow
}
exit $code
