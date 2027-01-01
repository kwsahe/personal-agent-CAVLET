# 비교 시험을 하면서 화면을 녹화한다. hwp-benchmark.ps1 -Real -Film 과 같다. 시작하기 전에 사용자에게 묻는다.
#   .\scripts\hwp-benchmark-record.ps1 -Budget 1
#   .\scripts\hwp-benchmark-record.ps1 -Budget 1.5 -Takes 3
# 녹화 원본은 demo\youtube\exaone-vs-claude\raw 에 남는다. 개인정보가 찍혔을 수 있으므로 Git 에 올리지 않고 남에게 주지 않는다.
param(
    [string[]]$Cases = @('K1', 'K2'),
    [string[]]$Models = @('k-exaone', 'claude-haiku-5-5', 'claude-sonnet-5-6'),
    [int]$Takes = 1,
    [double]$Budget = 0,
    [switch]$ReleaseStop,
    [string]$Logs = 'hangul'
)
& (Join-Path $PSScriptRoot 'hwp-benchmark.ps1') -Real -Film -Cases $Cases -Models $Models -Takes $Takes -Budget $Budget -Logs $Logs -ReleaseStop:$ReleaseStop
exit $LASTEXITCODE
