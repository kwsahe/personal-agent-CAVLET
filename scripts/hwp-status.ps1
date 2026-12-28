# 한글 시연이 어디까지 됐는지와 결과물의 경로를 보여 준다.
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$tools = Join-Path $root 'demo\youtube\hancom'
$env:PYTHONUTF8 = '1'
if (-not (Test-Path $python)) { Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red; exit 1 }
& $python "$tools\steps.py" status
exit $LASTEXITCODE
