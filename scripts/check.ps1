# 코드 검사와 시험. 실제 모델 API 는 부르지 않는다.
#   check.ps1          전부 (Docker Desktop 과 인터넷이 필요하고 몇 분 걸린다)
#   check.ps1 -Quick   브라우저·가상 데스크톱·인터넷이 필요 없는 시험만
param([switch]$Quick)
$root = Split-Path $PSScriptRoot -Parent
$bin = Join-Path $root '.venv\Scripts'
$env:PYTHONUTF8 = '1'
$failed = @()

function Invoke-Check($title, [scriptblock]$work) {
    Write-Host "`n■ $title" -ForegroundColor Cyan
    & $work
    if ($LASTEXITCODE -ne 0) { $script:failed += $title }
}

Push-Location (Join-Path $root 'apps\web')
Invoke-Check '화면 코드 형식' { npm run --silent typecheck }
Invoke-Check '화면 빌드' { npm run --silent build }
Pop-Location

Push-Location (Join-Path $root 'backend')
Invoke-Check '파이썬 코드 규칙' { & "$bin\ruff.exe" check app tests }
Invoke-Check '파이썬 코드 형식' { & "$bin\mypy.exe" app }
if ($Quick) {
    Invoke-Check '시험(빠르게)' { & "$bin\python.exe" -m pytest tests -q -m 'not browser and not gui and not web and not e2e' }
} else {
    Invoke-Check '시험(전부)' { & "$bin\python.exe" -m pytest tests -q -rs }
}
Pop-Location

if ($failed) { Write-Host "`n통과하지 못한 검사: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "`n모두 통과했습니다." -ForegroundColor Green
