# 끊긴 작업을 이어서 한다. 끝난 것은 다시 하지 않고, 마우스를 움직이는 단계는 스스로 시작하지 않는다.
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$tools = Join-Path $root 'demo\youtube\hancom'
$env:PYTHONUTF8 = '1'
if (-not (Test-Path $python)) { Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red; exit 1 }
& $python "$tools\steps.py" resume
exit $LASTEXITCODE
