# 구조

명세는 [개발 지시서 v0.2](../Personal_Agent_개발지시서_v0.2.md)와 그 [부록 A](../Personal_Agent_개발지시서_v0.2.md#부록-a-변경-이력)이고, 이 문서는 지금 코드가 실제로 어떻게 움직이는지 적는다. 왜 이렇게 정했는지는 [결정 기록](adr/)에 있다.

## 한눈에

```mermaid
flowchart LR
  user([사용자]) --> ui[비서 화면<br/>정적 파일]
  subgraph gram["LG 그램 (Windows)"]
    ui --> api["서버 프로세스<br/>FastAPI · 127.0.0.1:8321"]
    api <--> db[("SQLite<br/>대화·기억·작업·승인·비용")]
    worker["일꾼 프로세스<br/>한 번에 작업 하나"] <--> db
    api -. "켜고, 죽으면 다시 켬" .-> worker
    worker --> broker{"도구 브로커<br/>검증 → 정책 → 승인"}
    broker --> web["비서 전용 Chromium"]
    broker --> files["작업 폴더"]
    broker --> desk["가상 데스크톱 컨테이너<br/>네트워크 없음"]
    broker -. "켰을 때만" .-> host["제어 프로세스<br/>이 PC의 창 · Ctrl+Alt+F10"]
    worker --> router["모델 라우터"] --> gate["모델 호출 관문<br/>예산·개인정보 검사"]
    web --> proxy["접속 관문<br/>사설망 차단"]
  end
  gate --> ex["K-EXAONE<br/>무료 · 글 전용"]
  gate --> cl["Claude<br/>유료"]
  proxy --> net((공개 웹))
```

- 서버와 일꾼은 서로 부르지 않고 DB로만 이야기한다. 화면은 SSE로 DB의 이벤트를 읽는다. 그래서 어느 한쪽이 꺼져도 작업 상태가 남는다.
- 일꾼은 서버의 자식 프로세스다. 서버가 사라지면 표준 입력이 닫혀 스스로 멈춘다.
- 일꾼은 12초짜리 점유 표시를 3초마다 갱신한다. 두 개가 동시에 일하지 못한다.

## 작업 하나가 지나는 길

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> PLANNING: 일꾼이 가져감
  PLANNING --> RUNNING: 도구 사용
  RUNNING --> WAITING_APPROVAL: 승인 필요
  WAITING_APPROVAL --> QUEUED: 승인·거절
  RUNNING --> RETRY_WAIT: 일시 오류(최대 2번, 서버 혼잡은 40번)
  RETRY_WAIT --> PLANNING
  RUNNING --> WAITING_USER: 질문·불확실
  RUNNING --> PAUSED_BUDGET: 한도
  RUNNING --> PAUSED_POLICY: 비상 정지·모델 없음
  WAITING_USER --> QUEUED: 이어서 하기
  PAUSED_BUDGET --> QUEUED: 이어서 하기
  PAUSED_POLICY --> QUEUED: 이어서 하기
  RUNNING --> VERIFYING: 답이 나옴
  VERIFYING --> PLANNING: 부족함(한 번만, 더 강한 모델로)
  VERIFYING --> COMPLETED
  VERIFYING --> FAILED
```

1. 모델은 도구를 쓰겠다고 제안만 한다. `agents/harness.py`가 입력 모양을 검사하고, 정책을 묻고, 필요하면 승인을 받은 뒤 실행한다.
2. 한 단계가 끝날 때마다 체크포인트를 DB에 쓴다. 다시 켜면 그다음 단계부터 이어 간다.
3. 글 보내기처럼 되돌릴 수 없는 동작은 실행 전에 "시작함"을 먼저 적는다. 도중에 끊기면 다시 하지 않고 사용자에게 묻는다.
4. 모델이 "다 했다"고 말해도 `agents/verifier.py`가 읽은 페이지, 만든 파일, 근거 주소를 확인해야 끝난다.
5. 모델 호출 12번(무료인 K-EXAONE이 가상 데스크톱을 다룰 때만 20번, [ADR 0012](adr/0012-무료-가상-데스크톱은-20번.md)), 행동 30번(가상 데스크톱 25번, 이 PC 40번), 5분(가상 데스크톱 8분, 이 PC 10분)을 넘으면 멈춘다. 도구 하나는 180초 안에 끝나지 않으면 끊는다. 절전으로 멈춰 있던 시간은 세지 않는다. 다 쓴 답이 시간을 넘겨 왔으면 완료 점검까지는 마친다([ADR 0013](adr/0013-늦게-온-답도-완료로.md)). 같은 행동을 되풀이해도 멈춘다.

대화도 작업의 한 종류(`kind=chat`)라서 같은 엔진, 같은 비용 기록을 쓴다. 대화는 브라우저나 가상 데스크톱을 직접 쓰지 못하고 일을 제안만 한다.

## 모델 고르기

| 하는 일 | 자동 선택 | 이유 |
|---|---|---|
| 대화, 의도 파악, 계획, 기억 정리 | K-EXAONE | 무료, 글로 충분함 |
| 글로 읽는 웹 작업 | K-EXAONE | DOM을 글로 바꿔 줌 |
| 화면 그림을 봐야 할 때 | 고르지 않음 | 유료 모델이 필요하다고 알리고 멈춤 |
| 가상 데스크톱 | K-EXAONE | 화면을 글(요소 목록)로 바꿔 줌. 웹 화면에서 덮인 요소에는 무엇이 덮었는지도 적음 |
| 이 PC의 프로그램 | K-EXAONE | 위와 같음. Claude 세 모델도 직접 고르면 됨 |
| 점검을 통과하지 못해 다시 할 때 | 하던 모델 그대로 | 부족한 점을 알려 한 번 더. 더 비싼 모델로 올리지 않음 |
| K-EXAONE이 막혔을 때 | 고르지 않음 | 기다렸다 다시 부르고, 그래도 안 되면 멈춰서 물음 |

- 판단은 [router.py](../backend/app/providers/router.py), 모델별 기능은 [models.py](../backend/app/providers/models.py) 한 곳에 있다.
- K-EXAONE은 연결 확인에서 실제 도구 호출과 구조화 출력이 검증된 뒤에만 자동 선택에 들어간다. `{"name": "browser_open_url"}`처럼 글로 적은 JSON은 도구 호출로 치지 않는다.
- **"자동"은 무료만 쓴다.** 예외가 없다. 유료인 Claude는 직접 고를 때만 쓰고, Claude만 연결했을 때 "자동"으로 맡기면 멈춰서 고르게 한다([ADR 0010](adr/0010-자동은-언제나-무료.md)).
- 사용자가 직접 고른 모델은 바꾸지 않는다. 쓸 수 없으면 멈추고 이유를 말한다.
- 유료 호출은 작업·하루·누적 한도와 개발 시험의 용도별 상한을 모두 지켜야 나간다. Haiku 비교 시험은 작업 하나에 $0.05까지만 쓴다.
- 개발 시험은 첫 호출의 금액을 Claude Console과 맞춰 본 뒤에만 한다. 예외는 하나다. 기다리는 동안 사용자가 설정에서 허락하면 가상 데스크톱을 글로 다루는 Haiku 5.5 비교 시험만 할 수 있다([ADR 0011](adr/0011-haiku-임시-허락.md)).
- K-EXAONE 서버는 우리 한도가 남아 있어도 붐비면 429로 거절한다(`service is busy`). 2초부터 조금씩 늘려 최대 10초까지 쉬며 24번까지 다시 부르고, 그래도 안 되면 멈춰서 사용자를 기다린다([ADR 0009](adr/0009-붐비는-서버와-호출-한도.md)). 까닭은 일꾼 로그에 남는다.
- K-EXAONE은 1초에 1번만 받는다. 서버와 일꾼이 이 한도를 나눠 쓰므로 다음 차례를 DB에 적고, `gateway`가 보내기 직전에 그때까지(보통 1.2초 이내) 기다린다.
- 고른 이유는 호출마다 `model_calls.route_reason`에 남는다.
- 둘 다 연결되지 않았으면 연습 모드(`FakeProvider`)로 움직인다. 실제 모델로 시작한 작업이 도중에 연습 모드로 바뀌는 일은 없다.

## 모델 호출 관문

모든 호출은 [budget/gateway.py](../backend/app/budget/gateway.py)의 `invoke` 하나를 지난다. SDK를 다른 곳에서 부르면 시험이 실패한다.

```mermaid
flowchart TD
  a[호출 요청] --> b{유료?}
  b -- 예 --> c["최대 비용 계산"] --> d{"확정 + 예약 + 미정산 + 이번 최대액이<br/>누적·하루·작업 한도 안인가"}
  d -- 아니오 --> x[부르지 않음]
  d -- 예 --> e["한 트랜잭션으로 예약"] --> f[호출]
  f -- 응답 --> g[실제 사용량으로 정산]
  f -- "과금 안 됨이 확실" --> h[예약 해제]
  f -- "알 수 없음" --> i["미정산으로 남기고 쓴 돈으로 셈"]
  b -- 아니오 --> j{"K-EXAONE?"}
  j -- 예 --> k["사용 조건 재확인 → 개인정보 가리기 → 남았는지 재검사"] --> l[호출]
  j -- "연습 모드" --> l
```

금액은 정수 micro-USD다. 장부(`budget_ledger`)는 추가만 되고, DB 트리거가 수정과 삭제를 막는다. 누적 지출의 최고 기록은 DB 밖(`%USERPROFILE%\.personal-agent`)에도 남겨 DB가 지워진 것을 알아챈다.

## 기억

- `memories` 표와 SQLite FTS5 색인을 쓴다. 한국어는 조사가 붙어도 찾도록 낱말의 앞 두 글자로 찾는다.
- 대화에서 알게 된 것은 **후보**로만 들어가고 사용자가 확인해야 쓰인다. 사용자가 "기억해 줘"라고 하면 바로 저장한다.
- 작업마다 관련 있는 기억을 최대 8개까지 보낸다. 개발 시험(`purpose=dev`)에는 보내지 않는다. 전에 만든 파일도 개발 시험과 사용자의 일 사이에서는 주고받지 않는다.
- 지우거나 고치면 색인과 진행 중인 작업에서 빠지고, 그 기억을 바탕으로 했던 예전 답도 모델에게 다시 보내지 않는다. 예전 백업 파일에는 남는다.

## 브라우저와 가상 데스크톱

| | 브라우저 | 가상 데스크톱 |
|---|---|---|
| 어디서 | Windows에서 Playwright Chromium | Docker 컨테이너(Xvfb) |
| 프로필 | 비서 전용. 개인 Chrome과 따로 | 작업마다 새로 만들고 지움 |
| 네트워크 | 접속 관문을 지나 공개 주소만 | 없음 |
| 모델이 보는 것 | 글로 바꾼 페이지, 필요할 때만 그림 | Claude는 화면 그림, K-EXAONE은 요소 목록(글) |
| 파일 | 승인 받고 작업 폴더로 | 끝날 때 `/work`의 파일을 검사해 가져옴 |

### 글로 다루는 가상 데스크톱

K-EXAONE은 그림을 보지 못한다. 그래서 컨테이너 안의 도우미가 접근성 정보(AT-SPI)를 읽어 지금 창을 글로 바꾼다. 자세한 내용과 시험 결과는 [EXAONE_COMPUTER_USE.md](EXAONE_COMPUTER_USE.md)에 있다.

```mermaid
sequenceDiagram
  participant M as K-EXAONE
  participant H as 실행기 (harness.py)
  participant P as 도구와 정책 (desktop.py)
  participant U as 컨테이너 (ui.py)
  M->>H: 누르기 s3-12
  H->>P: 입력 모양 검사 뒤 판정 요청
  P->>U: s3-12가 무엇인가
  U-->>P: 단추 "Replace", 질문 창, 본문 지문
  alt 막아야 하는 일
    P-->>M: 하지 않음 + 까닭 + 지금 화면
  else 덮어쓰기·삭제
    P-->>H: 사용자 승인을 기다림
  else 괜찮은 일
    P->>U: 누르기
    U-->>M: 바뀐 화면 s4
  end
```

- 요소 번호는 화면마다 새로 매긴다. 모델이 받은 마지막 화면의 번호가 아니고 그사이 화면이 바뀌었으면 거절하고 지금 화면을 준다.
- 두 방식의 도구는 섞이지 않는다. 글로 다룰 때는 파일을 바로 쓰는 도구도 빠진다. 문서는 프로그램으로 만들어야 한다.
- 예전 작업이 만든 글 파일은 `/work/이전결과`에 복사해 넣는다. PC 폴더를 연결하지 않으므로 원본은 바뀌지 않는다. 비교 시험에는 넣지 않는다([아래](#비교-시험의-자료)).

### 그림으로 다루는 가상 데스크톱

Claude와 연습 모드는 화면 그림을 보고 좌표와 키를 보낸다. 위 그림에서 요소 번호가 좌표로 바뀔 뿐 나머지는 같다. 앱이 그 좌표에 무엇이 있는지 `ui.py`에 묻고 `desktop.py`의 같은 규칙으로 판정한 뒤, 화면이 그대로일 때만 누른다. 읽은 이름은 모델에게 보내지 않는다. 바탕화면과 작업 표시줄처럼 읽을 수 없는 자리는 누르지 않는다. 결정한 까닭은 [ADR 0006](adr/0006-vision-approval.md)에 있다.

### 비교 시험의 자료

모델 비교 시험(`purpose=dev`)은 사용자의 일과 다르게 다룬다. 어느 작업의 자료를 볼 수 있는지는 [isolation.py](../backend/app/tools/isolation.py) 한 곳에서 정한다.

| 자료 | 사용자의 일 | 독립 시험 | 이어 하는 시험 |
|---|---|---|---|
| 가상 데스크톱의 `이전결과` | 사용자의 일이 만든 글 | 비어 있음 | `follows`가 가리키는 앞 시험들의 결과 |
| 이 PC의 폴더 | `windows-test`(시험들의 자리는 뺌) | `windows-test\bench\<번호>` 새것 | 앞 시험과 같은 폴더 |
| 비서가 연 창 | 이어서 씀 | 앞의 창은 잊음 | 앞 시험의 창을 이어서 씀 |
| 브라우저 프로필 | 로그인해 둔 프로필 | 빈 프로필. 끝나면 지움 | 빈 프로필 |
| 기억 | 넣음 | 넣지 않음 | 넣지 않음 |

이어 하려면 앞 시험이 같은 모델, 환경, 보는 방식, 사고 수준으로 완료됐고 남긴 파일의 지문이 그대로여야 한다. 작업을 만들 때 서버가 확인한다. B03 → B04 → B05가 이렇게 이어진다([ADR 0014](adr/0014-시험마다-자료를-나눈다.md)).

### 이 PC의 프로그램

작업마다 `environment`(`docker` 또는 `windows`)와 `input_mode`(`visible` 또는 `accessibility`)를 저장한다. `windows`를 고르면 같은 도구가 컨테이너 대신 제어 프로세스(`python -m app.host`)에 연결되고, 판정 규칙만 [windows.py](../backend/app/tools/windows.py)의 것으로 바뀐다.

```mermaid
sequenceDiagram
  participant M as K-EXAONE
  participant W as 일꾼 (harness.py, windows.py)
  participant H as 제어 프로세스 (app/host)
  participant P as 이 PC의 창
  M->>W: 누르기 s3-12
  W->>H: s3-12가 무엇인가
  H-->>W: 단추 "일치", 계산기
  Note over W: 허용한 이름·키·폴더인지 판정
  W->>H: 누르기
  H->>P: 창과 요소, 가려졌는지 재확인
  H->>P: 마우스 이동과 클릭(표식을 붙인 입력)
  H-->>W: 바뀐 화면 s4
  W-->>M: 결과와 지금 화면
  P-->>H: 표식 없는 입력(사용자) → 바로 멈춤
```

- 일꾼과 제어 프로세스는 표준 입출력으로 JSON 줄을 주고받는다. 열린 포트가 없고, 일꾼이 사라지면 제어 프로세스도 끝난다.
- 비상 정지 단축키, 사용자 입력 감시, 마우스 이동은 제어 프로세스 안에서 돌아 모델의 답을 기다리는 동안에도 듣는다.
- 들은 비상 정지는 DB에 적힐 때까지 다시 적고, 그 전에는 움직이지 않는다. 푸는 것은 화면의 단추뿐이고, 풀어도 하던 작업은 "이어서 하기"를 눌러야 이어진다([ADR 0010](adr/0010-자동은-언제나-무료.md)).
- 상태 표시창은 초점을 받지 않고, 누를 자리를 가리면 비켜난다.
- 정한 까닭은 [ADR 0007](adr/0007-windows-native.md), 시험 결과는 [WINDOWS_COMPUTER_USE.md](WINDOWS_COMPUTER_USE.md)에 있다.

## 장치 경계

작업을 실제로 수행하는 장치는 `ExecutionBackend`로 나눠 두었고 지금은 `LocalGram` 하나다. 장부와 승인은 장치가 아니라 중앙 DB가 관리한다. 빅터스를 붙일 때는 이 계약을 구현하고, 상호 인증과 작업 폴더 전송을 먼저 설계해야 한다. `ENABLE_REMOTE_WORKER=true`로 바꾸면 시작을 거부한다.

## 폴더

| 위치 | 내용 |
|---|---|
| `apps/web` | Next.js 화면. 빌드한 정적 파일을 서버가 함께 제공한다 |
| `backend/app/core` | 설정, 승인 정책, 이벤트 |
| `backend/app/agents` | 실행 루프, 안내문, 점검, 장치 경계 |
| `backend/app/providers` | `claude`, `exaone`, `fake`, 라우터, 전송 검사, 약관·키 관리 |
| `backend/app/budget` | 단가표, 장부, 호출 관문 |
| `backend/app/tools` | 브라우저, 접속 관문, 가상 데스크톱(`gui` 그림, `desktop` 글, `ui_driver` 화면을 읽고 조작하는 장치의 경계), 파일 |
| `backend/app/host` | 이 PC의 창을 다루는 제어 프로세스. `guard` 멈춤 판단, `hand` 마우스와 키보드, `uia` 화면 읽기, `apps` 허용 프로그램, `panel` 상태 표시창, `client` 일꾼 쪽 연결 |
| `backend/app/memory` | 기억 저장과 검색 |
| `backend/app/worker` | 작업 가져오기, 복구, 청소 |
| `backend/app/api` | HTTP와 SSE. 명세는 실행 중 `/openapi.json` |
| `sandbox` | 가상 데스크톱 이미지. `ui.py`가 컨테이너 안에서 접근성 정보를 읽고 조작한다 |
| `data`, `workspace`, `backups` | 기록, 결과, 백업. Git에 올리지 않는다 |
