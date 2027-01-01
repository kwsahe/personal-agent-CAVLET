# 찍어 둔 녹화로 유튜브 영상, 쇼츠, 포트폴리오 영상, 자막과 대본을 만들고 검사한다. PC 를 움직이지 않고 모델도 부르지 않는다.
#   .\scripts\hwp-render.ps1                                          처음 형식(v1). 뒤에 촬영 폴더를 적을 수 있다
#   .\scripts\hwp-render.ps1 -Episode exaone_hwp -Target all -Preview  시안과 쇼츠 10초 샘플
#   .\scripts\hwp-render.ps1 -Episode exaone_hwp -Target shorts        한 편만
#   .\scripts\hwp-render.ps1 -Episode exaone_hwp -Target all -Resume   달라지지 않은 장면은 다시 쓴다
#   .\scripts\hwp-render.ps1 -Episode exaone_vs_claude -Rehearse -Preview    녹화하기 전에 가상 자료로 시안을 본다
param(
    [Parameter(Position = 0)][string]$Folder,
    [string]$Episode,
    [string]$Style,
    [string]$Target = 'all',
    [switch]$Preview,
    [switch]$Resume,
    [switch]$Rehearse,
    [int]$Jobs = 1
)
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
function Stop-Run([string]$why) { Write-Host $why -ForegroundColor Red; exit 1 }

if (-not (Test-Path $python)) { Stop-Run '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' }
if (-not $Episode) {
    if ($Style -or $Preview -or $Resume -or $Rehearse -or $Jobs -ne 1 -or $Target -ne 'all') {
        Stop-Run '-Style, -Target, -Preview, -Resume, -Rehearse, -Jobs 는 -Episode 와 함께 써 주세요. 예: -Episode exaone_hwp -Target shorts'
    }
    $more = @(if ($Folder) { $Folder })
    & $python (Join-Path $root 'demo\youtube\hancom\steps.py') render @more
    exit $LASTEXITCODE
}
if ($Target -notin 'all', 'shorts', 'demo', 'portfolio') { Stop-Run "-Target 은 all, shorts, demo, portfolio 가운데 하나입니다. (적은 값: $Target)" }
if ($Jobs -lt 1 -or $Jobs -gt 4) { Stop-Run '-Jobs 는 1에서 4까지입니다. 이 노트북에서는 1이나 2를 권합니다.' }

$kit = Join-Path $root 'demo\youtube\filmkit'
$common = @($Episode, '--target', $Target)
if ($Style) { $common += '--style', $Style }
if ($Rehearse) { $common += '--rehearse' }
$make = @($common) + @('--jobs', "$Jobs")
if ($Preview) { $make += '--preview' }
if ($Resume) { $make += '--resume' }
& $python (Join-Path $kit 'make.py') @make
if ($LASTEXITCODE -ne 0 -or $Preview) { exit $LASTEXITCODE }
Write-Host "`n만든 영상을 검사합니다. 화면의 글자를 모두 읽으므로 몇 분 걸립니다."
& $python (Join-Path $kit 'check.py') @common
exit $LASTEXITCODE
