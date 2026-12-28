# 찍어 둔 녹화로 유튜브 영상, 쇼츠, 포트폴리오 영상, 자막과 대본을 만들고 검사한다. PC 를 움직이지 않는다.
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$tools = Join-Path $root 'demo\youtube\hancom'
$env:PYTHONUTF8 = '1'
if (-not (Test-Path $python)) { Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red; exit 1 }
& $python "$tools\steps.py" render @args
exit $LASTEXITCODE
