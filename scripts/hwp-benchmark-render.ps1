# 비교 시험의 녹화와 결과로 2편 영상(본편, 쇼츠, 포트폴리오)과 자막, 대본을 만들고 검사한다. PC 를 움직이지 않고 모델도 부르지 않는다.
#   .\scripts\hwp-benchmark-render.ps1 -Rehearse -Preview    녹화하기 전에 가상 자료로 시안만 본다
#   .\scripts\hwp-benchmark-render.ps1 -Preview              실제 녹화로 시안과 쇼츠 10초 샘플
#   .\scripts\hwp-benchmark-render.ps1 -Target shorts        한 편만. demo, portfolio 도 된다
#   .\scripts\hwp-benchmark-render.ps1 -Resume               달라지지 않은 장면은 다시 쓴다
param([string]$Target = 'all', [switch]$Preview, [switch]$Resume, [switch]$Rehearse, [int]$Jobs = 1)
& (Join-Path $PSScriptRoot 'hwp-render.ps1') -Episode exaone_vs_claude -Target $Target -Preview:$Preview -Resume:$Resume -Rehearse:$Rehearse -Jobs $Jobs
exit $LASTEXITCODE
