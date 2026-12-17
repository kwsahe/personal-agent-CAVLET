# 처음 한 번 실행하는 설치. 다시 실행해도 기록과 설정 파일은 건드리지 않는다.
# 관리자 권한이 필요 없고, Python·Node.js·Docker 를 대신 설치하지 않는다.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Stop-Setup($text) { Write-Host "`n설치를 멈췄습니다: $text" -ForegroundColor Red; exit 1 }
function Invoke-Step($title, [scriptblock]$work) {
    Write-Host "`n■ $title" -ForegroundColor Cyan
    $global:LASTEXITCODE = 0
    & $work
    if ($LASTEXITCODE -ne 0) { Stop-Setup "'$title' 단계가 실패했습니다. 위에 나온 내용을 확인해 주세요." }
}

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Stop-Setup 'Python 3.12 가 필요합니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행해 주세요.'
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-Setup 'Node.js 22 이상이 필요합니다. https://nodejs.org/ 에서 설치한 뒤 다시 실행해 주세요.'
}

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Invoke-Step 'Python 실행 환경 만들기' { py -3.12 -m venv .venv } }
Invoke-Step 'Python 꾸러미 설치' { & $python -m pip install --disable-pip-version-check -q -r requirements.lock }
Invoke-Step '비서 전용 브라우저 설치' {
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $root '.browsers'
    & $python -m playwright install chromium
}
Invoke-Step '화면 만들기' {
    Push-Location (Join-Path $root 'apps\web')
    try {
        npm ci --no-fund --no-audit
        if ($LASTEXITCODE -eq 0) { npm run build }
    } finally { Pop-Location }
}

if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host "`n설정 파일 .env 를 만들었습니다. 키가 비어 있는 동안에는 연습 모드로 움직입니다."
}

# 가상 데스크톱은 Docker Desktop 이 있을 때만. 없어도 대화·웹·기억은 쓸 수 있다.
$docker = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
    try { docker info --format '{{.ServerVersion}}' 2>$null | Out-Null; $docker = ($LASTEXITCODE -eq 0) } catch { $docker = $false }
}
if ($docker) {
    Invoke-Step '가상 데스크톱 만들기' { docker compose build sandbox }
} else {
    Write-Host "`nDocker Desktop 이 꺼져 있거나 없어 가상 데스크톱은 건너뛰었습니다." -ForegroundColor Yellow
    Write-Host 'Docker Desktop 을 켠 뒤 이 스크립트를 다시 실행하면 이어서 준비합니다. 다른 기능은 지금도 쓸 수 있습니다.'
}

Write-Host "`n설치를 마쳤습니다. start.cmd 를 두 번 누르면 시작합니다." -ForegroundColor Green
