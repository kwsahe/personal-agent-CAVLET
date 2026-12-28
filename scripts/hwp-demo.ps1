# K-EXAONE 이 한글로 기획안을 만드는 과정을 실제로 시연하고 녹화한다. 시작하기 전에 사용자에게 묻는다.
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

& $python "$tools\steps.py" check
if ($LASTEXITCODE -ne 0) { exit 1 }
$what = "촬영 준비가 됐습니다. 화면 왼쪽 위(1920x1440)만 녹화하고, 배경은 단색 막으로 가립니다. 폴더 목록과 최근 문서는 편집할 때 가립니다."
if (-not (Confirm-Hands $what)) { Write-Host '녹화하지 않았습니다.'; exit 1 }
& $python "$tools\shoot.py" --agreed @args
if ($LASTEXITCODE -ne 0) { Write-Host "`n촬영이 끝까지 되지 않았습니다. 찍은 것은 지우지 않았습니다. scripts\hwp-status.ps1 로 상태를 봐 주세요." -ForegroundColor Red; exit 1 }
Write-Host "`n촬영을 마쳤습니다. scripts\hwp-render.ps1 을 실행하면 영상을 만듭니다." -ForegroundColor Green
