# 한글 제어의 모의 시험. 기본은 PC 를 움직이지 않는다.
#   hwp-test.ps1           모의 시험과 준비 상태 확인
#   hwp-test.ps1 -Real     실제 한글을 움직이는 드라이버 시험 (모델은 부르지 않는다)
#   hwp-test.ps1 -Exaone   무료 K-EXAONE 이 실제 한글로 문서를 쓰는 시험 (녹화하지 않는다)
param([switch]$Real, [switch]$Exaone)
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$tools = Join-Path $root 'demo\youtube\hancom'
$env:PYTHONUTF8 = '1'
if (-not (Test-Path $python)) { Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red; exit 1 }
function Confirm-Hands($what) {
    Write-Host "`n$what" -ForegroundColor Yellow
    Write-Host '실제 마우스와 키보드가 움직입니다. 끝날 때까지 PC 에서 손을 떼 주세요. 멈추려면 Ctrl+Alt+F10 을 누르세요.'
    return (Read-Host '시작하려면 예 라고 적고 Enter') -eq '예'
}

Push-Location (Join-Path $root 'backend')
$said = & $python -m pytest tests/test_hancom.py tests/test_hwp.py tests/test_hancom_film.py -q -p no:cacheprovider
$code = $LASTEXITCODE
Pop-Location
$said | Select-Object -Last 5
& $python "$tools\steps.py" tested $code "$($said | Select-Object -Last 1)"
if ($code -ne 0) { Write-Host '모의 시험이 통과하지 않아 여기서 멈춥니다.' -ForegroundColor Red; exit $code }
if (-not ($Real -or $Exaone)) { & $python "$tools\steps.py" check; exit $LASTEXITCODE }

& $python "$tools\steps.py" check
if ($LASTEXITCODE -ne 0) { exit 1 }
if ($Real) {
    if (-not (Confirm-Hands '시험용 새 문서로 한글을 움직여 봅니다. 3분쯤 걸립니다.')) { Write-Host '시작하지 않았습니다.'; exit 1 }
    & $python "$tools\drive.py"
} else {
    if (-not (Confirm-Hands 'K-EXAONE 에게 기획안 쓰기와 고치기, 무작위 행사 계획서 쓰기를 맡깁니다. 서버가 붐비면 30분 넘게 걸릴 수 있습니다.')) { Write-Host '시작하지 않았습니다.'; exit 1 }
    & $python "$tools\trial.py" K1 K2 K3 --fresh
}
exit $LASTEXITCODE
