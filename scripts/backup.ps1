# 기록 백업과 되돌리기
#   backup.ps1                         백업 파일 만들기 (비서가 켜져 있어도 된다)
#   backup.ps1 -Restore <백업 파일>     그 백업으로 되돌리기 (비서를 먼저 꺼야 한다)
#   backup.ps1 -CarryOver              기록을 잃어 유료 호출이 막혔을 때, 이전에 쓴 금액을 장부에 이어 적기
param([string]$Restore, [switch]$CarryOver)
$root = Split-Path $PSScriptRoot -Parent
$env:PYTHONUTF8 = '1'
$more = @()
if ($Restore) { $more = @('restore', (Resolve-Path $Restore -ErrorAction Stop).Path) }
if ($CarryOver) { $more = @('carry-over') }
Push-Location (Join-Path $root 'backend')
try { & (Join-Path $root '.venv\Scripts\python.exe') -m app.backup @more } finally { Pop-Location }
exit $LASTEXITCODE
