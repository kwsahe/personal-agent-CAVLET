# Excel 비교 시험 실행 안내

이 PC에서 Excel 비교 시험을 준비하고 돌리는 방법입니다. 무엇을 재는지는 [방법](EXCEL_BENCHMARK.md)에 있습니다.

## 하기 전에

- Excel에서 쓰던 문서를 저장하고 **모두 닫습니다.** 켜져 있으면 시작하지 않습니다.
- 평소 쓰는 비서를 끕니다. 시험 도구가 비서를 직접 켭니다.
- 메신저, 구글 드라이브처럼 알림 창을 띄우는 프로그램을 닫습니다. 창이 앞에 뜨면 비서가 멈춥니다.
- 충전기를 꽂습니다. 시험하는 동안에는 도구가 화면이 저절로 꺼지지 않게 합니다. PC의 설정은 바꾸지 않고 도구가 끝나면 풀립니다. **그동안 PC가 잠기지 않은 채로 있으니** 다른 사람이 만질 수 있는 곳에 두지 않습니다.
- `Win+L`로 직접 잠그면 비서가 멈춥니다. 잠금을 풀고 알림창의 **이어서 하기**를 누르면 이어 갑니다.
- 클립보드에 복사해 둔 것은 사라집니다.
- 시험하는 동안에는 마우스와 키보드를 건드리지 않습니다. 건드리면 비서가 멈추고, 화면 오른쪽 아래 알림창의 **이어서 하기**를 누르면 이어 갑니다.
- 멈추려면 `Ctrl+Alt+F10`을 누릅니다.

## 차례

**1. 준비 확인.** 보기만 하고 아무것도 움직이지 않습니다.

```powershell
.\scripts\excel-benchmark.ps1 -Check
```

**2. 모의 시험.** 가짜 모델과 가짜 Excel로 절차만 봅니다. PC를 움직이지 않고 돈도 들지 않습니다.

```powershell
.\scripts\excel-benchmark.ps1
```

**3. 단계 A: 제어 기능 확인.** 모델 없이 실제 Excel을 4분쯤 움직입니다. 비용은 없습니다. 여기서 통과한 것은 도구이고 AI가 아닙니다.

```powershell
.\scripts\excel-benchmark.ps1 -Drive
```

**4. 단계 B: 예비 시험.** 축소 자료로 실제 모델에게 맡깁니다. 무료인 K-EXAONE부터 합니다.

```powershell
.\scripts\excel-benchmark.ps1 -Real -Models k-exaone
```

유료 모델은 상한을 달러로 적어야 시작합니다. `-Budget`은 이번에 쓸 돈이 아니라 Excel 비교에 지금까지 쓴 돈을 모두 더한 상한입니다.

```powershell
.\scripts\excel-benchmark.ps1 -Real -Models claude-haiku-5-5 -Budget 0.1
```

**5. 단계 C: 본시험.** 1,200건으로 독립 과제 여덟 개를 합니다. `-Film`을 붙이면 녹화합니다.

```powershell
.\scripts\excel-benchmark.ps1 -Real -Set 본시험 -Film -Budget 1.5
```

**6. 연속 업무.** 모델이 자기가 저장한 파일로 이어 갑니다.

```powershell
.\scripts\excel-benchmark.ps1 -Real -Set 연속 -Models k-exaone,claude-haiku-5-5 -Budget 1.5
```

**7. 보고서.** 실제 시험은 `-Real`을 함께 적습니다. 빼면 모의 시험의 보고서입니다.

```powershell
.\scripts\excel-benchmark.ps1 -Report -Real -Open
```

## 끊겼을 때

같은 명령을 다시 치면 마친 과제는 건너뛰고 남은 것부터 이어 갑니다. 이미 쓴 돈은 다시 0부터 세지 않습니다.

| 안내 | 할 일 |
|---|---|
| Excel이(가) 켜져 있어 시작하지 않습니다 | 쓰던 문서를 저장하고 Excel을 닫습니다 |
| 비상 정지가 켜져 있습니다 | 누른 까닭을 확인한 뒤 같은 명령에 `-ReleaseStop`을 붙입니다 |
| 이 기록 폴더의 성적은 지금과 다른 앱 코드로 잰 것입니다 | 앱을 고친 뒤입니다. `-Logs excel-2`처럼 새 폴더를 정합니다. 앞의 기록은 남습니다 |
| 이 기록 폴더의 성적은 지금과 다른 채점기로 매긴 것입니다 | 채점 기준을 고친 뒤입니다. 위와 같이 새 폴더를 정합니다 |
| 채점을 두 번 하지 못해 멈춥니다 | 괄호 안의 까닭을 봅니다. 모델의 실패가 아니라 채점하는 쪽의 문제입니다. 모델이 저장한 파일은 기록 폴더의 `docs`에 남습니다 |
| Excel 창을 치우지 못해 멈춥니다 | Excel을 직접 닫고 같은 명령을 다시 칩니다 |
| 예산 때문에 멈췄습니다 | 하루 한도라면 다음 날 이어서 합니다. 한도를 올리지 않습니다 |

## 결과가 있는 곳

모두 `demo\benchmark\logs\excel`에 있고 Git에 올리지 않습니다.

| 자리 | 내용 |
|---|---|
| `live.jsonl` | 실제 시험의 기록. 한 줄이 과제 하나 |
| `docs\` | 모델마다 저장한 통합 문서. 받은 파일도 함께 |
| `base\` | 모든 모델이 똑같이 받은 기준 파일 |
| `report\` | HTML, Markdown, CSV, JSON 보고서 |
| `server.log` | 비서의 기록 |

녹화 원본은 `demo\youtube\exaone-vs-claude\raw`에 있습니다. 개인정보가 찍혔을 수 있으니 남에게 주지 않습니다.
