# 한글 시연 메뉴
$here = $PSScriptRoot
while ($true) {
    Write-Host "`nCAVLET 한글 시연" -ForegroundColor Cyan
    Write-Host '  1. 환경 점검'
    Write-Host '  2. 한글 조작 시험'
    Write-Host '  3. 실제 시연 및 녹화'
    Write-Host '  4. 영상 자동 편집'
    Write-Host '  5. 중단된 작업 이어서 진행'
    Write-Host '  6. 결과물 폴더 열기'
    Write-Host '  0. 끝내기'
    switch (Read-Host '번호') {
        '1' { & "$here\hwp-check.ps1" }
        '2' { & "$here\hwp-test.ps1" -Real }
        '3' { & "$here\hwp-demo.ps1" }
        '4' { & "$here\hwp-render.ps1" }
        '5' { & "$here\hwp-resume.ps1" }
        '6' { $out = Join-Path (Split-Path $here -Parent) 'demo\youtube\exaone-hwp'; if (Test-Path $out) { Invoke-Item $out } else { Write-Host '아직 결과물이 없습니다.' } }
        '0' { return }
        default { Write-Host '0부터 6까지의 번호를 적어 주세요.' }
    }
}
