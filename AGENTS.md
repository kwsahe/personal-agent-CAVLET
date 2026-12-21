# 코드를 고치는 에이전트를 위한 규칙

명세는 [`Personal_Agent_개발지시서_v0.2.md`](Personal_Agent_개발지시서_v0.2.md)다. 충돌하면 부록 A(최신 변경), 본문, 이 파일 순으로 따른다.

## 반드시

- 화면, 오류 안내, 커밋 설명, 문서, 사용자에게 하는 말은 한국어로 쓴다.
- 모델 호출은 `backend/app/budget/gateway.py`의 `invoke`만 쓴다. `anthropic`은 `providers/claude.py`에서만 import한다.
- 새 도구는 `assess`에서 위험을 판정하고, 되돌릴 수 없으면 `side_effect=True`로 표시한다. 판단할 수 없으면 막는다.
- 금액은 정수 micro-USD다. 단가는 `budget/pricing.py`, 모델 기능은 `providers/models.py`에만 적는다.
- 시험에서 실제 모델 API를 부르지 않는다. 실제 호출은 사용자가 키를 넣고 허락한 뒤에만 한다.
- 고친 뒤에는 `scripts\check.ps1`을 돌리고, 하지 못한 검사는 하지 못했다고 적는다.
- 동작이 바뀌면 `docs/PROGRESS.md`에 결과와 오류를 기록한다. 설계 결정이 바뀌면 `docs/adr/`에 새 글을 더한다.
- 기능이나 상태가 바뀌면 `README.md`의 "진행 상황"도 같은 커밋에서 고친다(마지막 갱신 날짜, 표, 최근에 한 일, 다음에 할 일). 실제로 확인한 것만 완료로 적는다.
- README의 GIF는 `demo\windows\cut.py gif`로 만들어 `docs/media`에 둔다. 넣기 전에 모든 프레임에서 개인정보가 보이지 않는지 본다. 영상과 녹화 원본은 Git에 올리지 않는다.

## 하지 않는다

- 키를 채팅, 코드, Git, 로그에 적지 않는다. 사용자에게 붙여 넣으라고 하지 않는다.
- `data/`, `workspace/`, `backups/`, `.env`, `%USERPROFILE%\.personal-agent`를 지우거나 덮어쓰지 않는다. 시험은 `tests/conftest.py`처럼 임시 폴더에서 한다.
- 만들지 않은 기능을 화면에 보이지 않는다. 진행률과 결과를 지어내지 않는다. P2 이후 기능은 문서로만 남긴다.
- 예산 한도, 승인, 개인정보 검사를 시험을 통과시키려고 느슨하게 하지 않는다.
- 다른 저장소(REA 포함)를 고치거나 의존하지 않는다.
- 개인 Chrome 프로필을 조작하지 않는다.
- 이 PC의 화면은 `app/host`만 다룬다. 다른 곳에서 마우스나 키보드 입력을 만들지 않는다. 허용 프로그램, 키, 폴더를 늘리려면 사용자에게 먼저 묻는다. 실제 마우스를 움직이는 시험(`demo/windows/run.py`)과 녹화도 사용자가 허락한 때에만 돌린다.

## 알아 둘 것

- 화면은 `apps/web`에서 `npm run build`로 만들고 서버가 정적 파일을 내준다. 개발 서버는 쓰지 않는다.
- `.ps1` 파일은 UTF-8 BOM과 CRLF로 저장한다. BOM이 없으면 Windows PowerShell 5.1에서 한글이 깨진다.
- DB 구조를 바꾸면 `backend/app/db/migrations/versions`에 새 파일을 더한다. 이미 있는 파일은 고치지 않는다.
- Claude 5.5 계열은 `temperature`와 답 미리 채우기를 받지 않는다. 생각 블록은 받은 그대로 돌려보내고, 지난 메시지는 고치지 않고 뒤에 덧붙이기만 한다.
- `app/host`는 따로 도는 프로세스다. 일꾼과 표준 입출력으로만 말하고 포트를 열지 않는다. 비상 정지(`Ctrl+Alt+F10`)는 이 프로세스가 듣는다. 설계는 `docs/adr/0007-windows-native.md`에 있다.
- 일부러 단순하게 만든 곳에는 `ponytail:` 주석으로 한계를 적어 두었다.

## 자주 쓰는 명령

`backend`에서 실행한다.

```powershell
..\.venv\Scripts\python.exe -m pytest tests -q -m "not browser and not gui and not web and not e2e"
```

```powershell
..\.venv\Scripts\ruff.exe check app tests
```

```powershell
..\.venv\Scripts\mypy.exe app
```
