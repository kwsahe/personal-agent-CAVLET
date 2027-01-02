# 영상 템플릿으로 영상을 만든다. 3D 장면, 본편, 쇼츠, 포트폴리오, 해설, 검사를 이 명령 하나로 한다.
# PC 를 움직이지 않고, 모델을 부르지 않고, 인터넷도 쓰지 않는다. 끊기면 같은 명령으로 이어서 만든다.
#   .\scripts\film.ps1 look                       장면마다 한 장씩 시안 (-Target demo 처럼 한 편만 볼 수 있다)
#   .\scripts\film.ps1 plan                       만들지 않고 할 일의 양만 본다 (새로 그릴 3D 장수, 만들 조각, 만들 음성)
#   .\scripts\film.ps1 stills                     3D 장면의 대표 그림만
#   .\scripts\film.ps1 scene -Scene models -Draft 3D 장면 하나를 작고 빠르게
#   .\scripts\film.ps1 3d                         모든 3D 장면
#   .\scripts\film.ps1 preview                    3D 미리 보기 영상
#   .\scripts\film.ps1 demo | shorts | portfolio  한 편 (달라진 장면만 새로 만든다)
#   .\scripts\film.ps1 voice -Write              아직 음성이 없는 문장만 적는다. 음성을 만든 뒤 -Write 없이 다시 하면 영상에 얹는다
#   .\scripts\film.ps1 check                      만든 영상을 검사한다
#   .\scripts\film.ps1 thumbs                     썸네일로 쓸 큰 그림
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('look', 'plan', 'stills', 'scene', '3d', 'preview', 'demo', 'shorts', 'portfolio', 'voice', 'check', 'thumbs')][string]$Do,
    [string]$Episode = 'excel_ai_battle',
    [ValidateSet('all', 'preview', 'demo', 'shorts', 'portfolio')][string]$Target = 'all',
    [string]$Scene,
    [string]$Voice,
    [switch]$Draft,
    [switch]$Write,
    [ValidateRange(1, 4)][int]$Jobs = 1
)
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
function Stop-Run([string]$why) { Write-Host $why -ForegroundColor Red; exit 1 }

if (-not (Test-Path $python)) { Stop-Run '아직 설치하지 않았습니다. 먼저 scripts\setup.ps1 을 실행해 주세요.' }
if ($Do -eq 'scene' -and -not $Scene) { Stop-Run '어느 장면인지 -Scene 으로 적어 주세요. 예: -Scene models' }

$kit = Join-Path $root 'demo\youtube\filmkit'
$space = Join-Path $root 'demo\youtube\filmkit3d\render.py'
$one = @($Episode, '--target', $Target)
$small = @(if ($Draft) { '--draft' })
switch ($Do) {
    'look' { & $python (Join-Path $kit 'make.py') @one --preview --jobs $Jobs }
    'plan' { & $python (Join-Path $kit 'make.py') @one --plan }
    'stills' { & $python $space @one --still @small }
    'scene' { & $python $space @one --scene $Scene @small }
    '3d' { & $python $space @one @small }
    'thumbs' { & $python $space $Episode --thumbs }
    'check' { & $python (Join-Path $kit 'check.py') @one }
    'voice' {
        $name = if ($Voice) { $Voice } else { '내목소리' }
        $more = @(if ($Write) { '--write' })
        & $python (Join-Path $kit 'voice.py') @one --voice $name @more
    }
    default { & $python (Join-Path $kit 'make.py') $Episode --target $Do --resume --jobs $Jobs }
}
exit $LASTEXITCODE
