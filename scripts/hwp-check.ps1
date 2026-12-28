# 한글 시연의 설치와 조건만 검사한다. 한글을 켜거나 마우스를 움직이지 않는다.
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$tools = Join-Path $root 'demo\youtube\hancom'
$env:PYTHONUTF8 = '1'
if (-not (Test-Path $python)) { Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red; exit 1 }
& $python "$tools\steps.py" check
exit $LASTEXITCODE
