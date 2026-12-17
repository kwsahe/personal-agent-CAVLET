# 비서를 켜고 브라우저로 화면을 연다. 이 창을 닫거나 Ctrl+C 를 누르면 비서도 멈춘다.
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$port = 8321
$line = Get-Content (Join-Path $root '.env') -Encoding utf8 -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\s*APP_PORT\s*=\s*(\d+)' } | Select-Object -Last 1
if ($env:APP_PORT) { $port = $env:APP_PORT } elseif ($line) { $port = [regex]::Match($line, '\d+').Value }
$url = "http://127.0.0.1:$port"

if (-not (Test-Path $python) -or -not (Test-Path (Join-Path $root 'apps\web\out\index.html'))) {
    Write-Host '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' -ForegroundColor Red
    exit 1
}

function Test-Assistant {
    try { $h = Invoke-RestMethod "$url/health" -TimeoutSec 2; return [bool]($h.db -and $h.worker) } catch { return $false }
}

if (Test-Assistant) {
    Write-Host "이미 켜져 있습니다: $url"
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "$port 번 포트를 다른 프로그램이 쓰고 있습니다. .env 의 APP_PORT 를 다른 숫자로 바꿔 주세요." -ForegroundColor Red
    exit 1
}

$env:PYTHONUTF8 = '1'
$server = Start-Process $python -ArgumentList '-m', 'app.main' -WorkingDirectory (Join-Path $root 'backend') -NoNewWindow -PassThru
$null = $server.Handle  # 이 줄이 없으면 끝난 뒤 종료 코드를 읽지 못한다
try {
    $ready = $false
    for ($i = 0; $i -lt 120 -and -not $server.HasExited -and -not $ready; $i++) { Start-Sleep -Milliseconds 500; $ready = Test-Assistant }
    if ($server.HasExited) { Write-Host '비서를 켜지 못했습니다. 위에 나온 내용을 확인해 주세요.' -ForegroundColor Red; exit 1 }
    if (-not $ready) { Write-Host '1분이 지나도 준비되지 않아 멈췄습니다.' -ForegroundColor Red; exit 1 }
    Write-Host "`n준비됐습니다: $url" -ForegroundColor Green
    Write-Host '이 창을 닫거나 PC 가 꺼지거나 절전 상태가 되면 비서도 일을 멈춥니다. 다시 켜면 하던 곳부터 이어 갑니다.'
    if (-not $NoBrowser) { Start-Process $url }
    $server.WaitForExit()
} finally {
    # Ctrl+C 를 누르면 서버도 같이 받는다. 하던 단계를 저장하고 브라우저를 닫을 시간을 준다.
    if ($ready) { $null = $server.WaitForExit(20000) }
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}
