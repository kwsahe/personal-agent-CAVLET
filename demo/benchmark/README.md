# 모델 비교 시험

같은 일을 여러 모델에게 시키고 화면, 파일, 정답으로 채점한다. 모델이 "다 했다"고 한 말은 점수에 넣지 않는다. 결과는 [docs/MODEL_BENCHMARK.md](../../docs/MODEL_BENCHMARK.md)에 있다.

이 도구는 사용자 역할(부탁, 승인)과 채점만 한다. 모델은 비서의 API로만 부르고, 비용 장부도 비서의 것 하나뿐이다.

## 돌리기

저장소 폴더에서 실행한다. 아무 말도 붙이지 않으면 모의 시험이다. 돈이 들지 않고 이 PC의 화면도 건드리지 않는다.

```powershell
.venv\Scripts\python.exe demo\benchmark\run.py 1차
```

K-EXAONE의 실제 시험은 `--live`를 붙인다. 무료이고 가상 데스크톱에서만 움직인다. Docker Desktop을 켜 두어야 한다.

```powershell
.venv\Scripts\python.exe demo\benchmark\run.py --live 1차
```

Claude는 유료다. 평소 쓰는 비서를 켜 두고 [첫 연결 시험](../../docs/CLAUDE_LIVE_REPORT.md)을 마친 뒤에만 돌아간다. 이번에 쓸 수 있는 가장 큰 돈을 꼭 적는다.

```powershell
.venv\Scripts\python.exe demo\benchmark\run.py --live --model claude-haiku-5-5 --budget 0.6 1차
```

이 PC에서 하는 시험은 실제 마우스와 키보드가 움직인다. 하던 일을 저장하고 손을 뗀 뒤에만 `--allow-mouse`를 붙인다.

```powershell
.venv\Scripts\python.exe demo\benchmark\run.py --live --place windows --allow-mouse 1차
```

보고서와 CSV를 새로 만든다.

```powershell
.venv\Scripts\python.exe demo\benchmark\report.py
```

## 고를 수 있는 것

| 옵션 | 뜻 |
|---|---|
| `B01` … `B18`, `B18w`, `S01` … `S03` | 시험 번호. 여러 개를 적어도 된다 |
| `1차` `2차` `3차` `안전` `보충` | 묶음 |
| `--model` | `k-exaone`(기본), `claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6`. 여러 번 쓸 수 있다 |
| `--place` | `docker`(기본), `windows` |
| `--mode` | `accessibility`(글, 기본), `vision`(그림. 가상 데스크톱의 Claude만) |
| `--input` | 이 PC에서 누르는 방법. `visible`(마우스를 움직임), `accessibility`(움직이지 않음) |
| `--effort` | 사고 수준. 비우면 모델의 기본 |
| `--takes` | 회차 수. 3번까지 |
| `--budget` | 이번에 쓸 수 있는 가장 큰 돈(달러). 유료 모델이면 꼭 적는다 |

`--budget`은 작업 한도($0.50)까지 여유가 있을 때만 다음 시험을 시작한다. 그래서 0.5보다 작게 적으면 아무것도 시작하지 않는다.

## 멈추고 이어서 하기

- 같은 명령을 다시 치면 끝난 시험은 건너뛰고 남은 것부터 한다.
- 도중에 꺼졌으면 비서가 하던 작업을 찾아 이어받는다. 같은 일을 두 번 시키지 않는다.
- 예산에 닿으면 그 시험은 적지 않고 멈춘다. 다음 날 같은 명령을 치면 된다.
- 방해가 일어나지 않았거나 사람이 마우스를 건드린 시험은 "무효"로 적고 다시 한다.
- 이 PC의 B04와 B05는 앞 시험의 창을 이어서 쓴다. B03이 끝난 뒤 멈췄으면 그 회차에서는 이어 할 수 없으므로 다음 회차(`--takes`)에서 셋을 함께 돌린다.
- 금액이 정해지지 않은 호출이 있으면 예약했던 금액만큼 쓴 것으로 보고 `--budget`에서 뺀다.

## 공평하게 하려고 정한 것

- 문제, 자료, 무작위 값은 시험 번호와 회차로만 정해진다. 어느 모델인지는 문제를 만드는 코드에 넘기지 않는다.
- 회차가 바뀌면 파일 이름, 숫자, 단추 자리가 바뀐다.
- 정답과 누르는 순서를 모델에게 알려 주지 않는다.
- "첫 시도 성공"은 통과했고 완료 점검이 되돌려 보낸 적도 없는 것이다. 서버가 붐벼 거절당하거나 이어서 하기를 누른 것은 모델의 실패로 치지 않고 따로 센다.
- 모델끼리는 모두가 푼 같은 문제로만 견준다. 그림으로 한 것과 글로 한 것도 섞지 않는다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `scenarios.py` | 문제, 자료, 정답 |
| `verifier.py` | 채점 |
| `metrics.py` | 시간, 호출, 토큰, 비용 |
| `run.py` | 실행, 이어서 하기, 예산 확인 |
| `mock.py` | 모의 모델과 가짜 PC |
| `report.py` | 보고서와 CSV |
| `logs/` | 원본 기록과 답 전문. Git에 올리지 않는다 |
