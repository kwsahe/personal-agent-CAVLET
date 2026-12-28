# Personal Agent — 개발 지시서 v0.2

> 작성·공식 자료 확인 기준일: 2026-12-16 (KST)  
> 문서 상태: 사용자 8개 결정 반영 / 신규 프로젝트 MVP 착수 확정본  
> 대상: Claude Code, Codex 등 코드 작성 에이전트  
> 프로젝트명: Personal Agent (가칭, 기존 REA와 독립된 신규 저장소)  
> 핵심 제약: **Claude API 누적 지출 최대 USD 50.00. 사용자 추가 승인 없는 예산 갱신 금지.**  
> 변경: 2026-12-16 K-EXAONE API 추가. 본문과 다른 부분은 [부록 A](#부록-a-변경-이력)가 우선한다.

---

## 0. 개발 에이전트에게 전달하는 최상위 지시

당신은 개인형 상시 AI 에이전트의 수석 개발자다. 피클(Pickle)과 ChatGPT Dots의 공개 기능을 참고하여, 사용자의 지시를 받고 실제 웹·컴퓨터 작업을 수행하며 장기 기억을 형성하는 독립적인 개인 AI 비서를 구현한다. 초기에는 개인용으로 만들고 향후 상용화를 대비한다. 두 제품의 비공개 내부 기술을 추정해 사실처럼 기술하거나 브랜드·UI를 그대로 복제하지 않는다.

- 최우선 목표는 **실제로 일을 수행하고, 중단 후 복구할 수 있으며, 지출과 권한이 통제되는 시스템**이다. 챗봇이나 시연 영상에 그치지 않는다.
- 반드시 독립 신규 저장소에서 개발한다. 기존 REA는 사용자가 경로를 제공하고 재사용을 승인한 경우에만 읽기 전용으로 조사하여 세션·이벤트·정책·어댑터 등 필요한 모듈을 선별 이식한다. 기존 저장소를 수정하거나 의존 경로로 연결하지 않는다. 이전 프로젝트가 없어도 개발을 진행한다.
- 개발 전 `git status`, 디렉터리 구조, 환경, 설치된 도구, 테스트 명령을 확인한다. 변경 사항이 있는 파일은 충돌 없이 보존한다.
- P0의 안전한 실행 기반을 검증한 뒤 P1의 웹 조작·Computer Use·기억 통합을 완성한다. 예약/능동 실행보다 이 세 가지를 먼저 출시한다. 한 번에 전체 기능을 만들지 않는다. 불필요한 의존성이나 유료 인프라를 추가하지 않는다.
- 실제 Claude API 호출은 예산 모듈과 가짜 공급자 테스트를 통과한 뒤에만 허용한다. API 키를 요청하더라도 채팅·코드·Git에 붙여 넣으라고 안내하지 않는다. 사용자가 로컬 환경에 직접 설정하도록 한다.
- 전화, 결제, 외부 메시지 발송, 실제 데이터 삭제, 계정 설정 변경, 호스트 PC 제어는 승인되지 않은 기본 범위다. 이 문서는 그러한 행위에 대한 실행 권한을 부여하지 않는다.
- 매 단계 완료 시 구현한 기능, 실제 테스트 결과, 변경 파일, 미해결 이슈, 비용을 `docs/PROGRESS.md`에 기록한다. 미실행 테스트를 성공으로 표시하지 않는다.

## 1. 제품 목표 및 MVP 범위

### 1.1 확정된 제품 방향

| 항목 | 사용자 확정 사항 |
|---|---|
| 목적 | 개인용 → 향후 상용 서비스 |
| 프로젝트 | 기존 REA와 별도의 신규 프로젝트, 필요한 기술만 재사용 |
| 초기 장비 | LG 그램 Windows PC 한 대만 사용 |
| 향후 장비 | HP 빅터스 연결 가능하도록 설계, 현재 연결·구매·서버 운영 없음 |
| 핵심 기능 | A. 실제 웹 업무 수행 / C. Computer Use / D. 대화 기반 장기 기억 |
| UI | 피클을 참고한 친근한 개인 비서형 인터페이스, 독자적인 디자인 |
| 예산 | Claude API 일회성 누적 최대 $50, 월별 갱신 금지 |
| 모델 | Claude API만 실제 연결, 다른 모델은 확장 인터페이스만 마련 |
| 접속 | 초기 PC 전용, localhost, 모바일·외부 접속 제외 |

### 1.2 대표 사용 시나리오

- 공개 웹사이트에 접속하여 여러 페이지의 정보를 읽고 비교하며 실제 출처를 포함한 결과를 제공한다.
- 사용자가 직접 로그인한 격리 브라우저에서 승인된 계정의 정보를 찾아 정리한다. 게시·제출 등 외부 쓰기는 별도 승인 및 지원 범위 검증 전에는 실행하지 않는다.
- AI 전용 가상 데스크톱에서 프로그램을 열고 마우스·키보드를 조작해 파일을 작성하거나 저장한다. 사용자는 화면과 실행 상태를 확인하며 중단할 수 있다.
- 대화 중 사용자가 알려준 선호 또는 과거 성공 작업을 기억하고, 다음 대화·업무에 출처와 함께 재사용한다.
- 실행 도중 앱을 닫거나 API 오류가 나면 작업 기록과 부분 산출물이 남는다. 그램이 꺼진 동안에는 실행할 수 없다.

### 1.3 우선순위

| 구분 | 범위 | 완료 기준 |
|---|---|---|
| P0 | 채팅, 모델 연동, 비용 가드, 영속 실행 엔진, 승인, 기본 기억, 기본 PC UI | 무료 모의 테스트 및 제한된 실 API 검증 통과 |
| P1 (MVP) | 실제 Browser Use, 격리 GUI Computer Use, 대화 기억 검색·수정·삭제, 실행 화면, 증거·파일 결과 | 세 가지 핵심 기능을 각각 E2E로 검증하고 통합 시나리오 통과 |
| P2 (후속) | 예약·조건 감시·능동 업무, 고급 기억, 이메일/일정 연동 | 별도 사용자 승인 후 개발, 초기 MVP 완료 조건 아님 |
| P3 (후속) | 빅터스 원격 worker, 선택적 Windows 앱 제어, 음성·전화, 다중 사용자 상용화, 모바일 | 별도 권한·보안·예산 검토 후 개발 |

MVP는 단일 사용자, 단일 에이전트 실행 엔진이다. 다중 캐릭터/멀티 에이전트, 자체 LLM 학습, 유료 서버, 외부 공개, 결제·전화는 초기 범위에서 제외한다. 상용화를 대비해 소유자 ID와 모델·도구 인터페이스를 분리하되 초기부터 복잡한 멀티테넌트 인프라를 구축하지 않는다.

## 2. 기술 스택과 실행 환경

| 영역 | 기본 선택 | 지시 사항 |
|---|---|---|
| 프론트엔드 | Next.js / React / TypeScript | 독립 PC용 개인 비서 UI, 로컬 브라우저로 실행 |
| 백엔드 | Python / FastAPI | Pydantic 계약, 공식 Anthropic SDK |
| Agent Harness | 자체 경량 실행 루프 | Messages API, 도구 레지스트리, 모델 어댑터 |
| 저장소 | SQLite WAL + SQLAlchemy + Alembic | 단일 사용자 MVP. PostgreSQL 전환 경계 마련 |
| 검색·기억 | SQLite FTS5 + 구조화 메타데이터 | 벡터 DB/유료 임베딩은 평가 후에만 추가 |
| 작업 실행 | 독립 Python worker + DB 기반 durable queue | lease, heartbeat, 재시도, 멱등성, 단일 worker 기본 |
| 스케줄 | APScheduler 또는 경량 DB 기반 scheduler | P2에서 예약 정의를 DB에 영속화하고 중복 실행 방지 |
| 이벤트 | SSE + DB 이벤트 로그 | 브라우저 연결이 끊겨도 실행 지속, 재연결 후 이벤트 복원 |
| 웹 조작 | Playwright Chromium | 테스트 전용 브라우저 프로필, DOM 우선 |
| GUI 조작 | 격리 Linux 데스크톱 + Claude Computer Use | Xvfb/가상 데스크톱, 선택적으로 noVNC 읽기 전용 미리보기 |
| 배포 | 그램의 Windows 11 + 필요 시 WSL2/Docker Compose 또는 격리 VM | 초기에는 필요 시 앱을 실행하는 방식. 추가 서버 구매 금지 |
| 테스트 | pytest, 프론트엔드 테스트, Playwright E2E | 가짜 LLM을 기본 사용. 실제 API 테스트 별도 플래그 |

구체적인 패키지 버전은 구현 시 공식 호환성과 설치 환경을 확인하여 lockfile에 고정한다. 최신 버전이라는 이유만으로 기존 프로젝트를 업그레이드하지 않는다. 기존 REA의 UI·코어는 신규 프로젝트의 필수 의존성이 아니다. Electron 패키징도 MVP 검증 후 검토한다.

### 2.1 그램 단독 실행 및 빅터스 확장 경계

- Phase 0에서 `wsl --status`, `wsl -l -v`, 가상화 지원, 설치된 Python/Node/Git, 여유 디스크·RAM을 읽기 전용으로 확인한다. 실제 사양은 추정하지 않는다. WSL/Docker/VM 설치 또는 관리자 권한 변경은 사용자에게 안내하고 승인받는다.
- 기본 UI/API/SQLite/worker는 그램 한 대에서 실행한다. Browser Use는 별도 프로필, GUI는 격리 Linux 데스크톱을 우선한다. WSL 또는 컨테이너 자체만으로 강한 보안 격리가 보장되지는 않으므로 실제 계정·민감 업무는 격리 VM과 정책 검증 후 지원한다.
- 유휴 상태에는 API 호출 0회, worker 동시 실행 1개, 브라우저·GUI 환경은 필요할 때 시작하고 작업 종료 후 정리한다. 초기 자원 목표는 실측 후 기록하며 하드웨어 추가 구매를 전제로 하지 않는다.
- `ExecutionBackend` 인터페이스에 `local_gram` 구현을 두고 `remote_worker`는 계약만 정의한다. 작업 ID, capability, artifact manifest, heartbeat, cancel, 결과·비용 귀속을 인터페이스에 포함한다. 초기에는 네트워크 원격 worker 코드나 포트를 활성화하지 않는다.
- 추후 빅터스에 worker를 설치하더라도 그램의 예산 ledger와 승인 엔진이 중앙 권한을 유지한다. 인증된 전송, 별도 장치 등록·철회, TLS 또는 사설 터널을 새 단계에서 검증한다. SQLite DB를 네트워크 공유 폴더에 두지 않는다.
- 기본 실행은 PC용 localhost 웹 앱이다. 모바일 웹, 네이티브 모바일, 공개 도메인, 원격 접속은 제외한다.

## 3. 전체 아키텍처

```mermaid
flowchart TD
    UI[Web UI / 사용자] --> API[FastAPI / 인증]
    API --> DB[(SQLite / 작업·기억·이벤트)]
    API --> POLICY[승인 및 정책]
    SCHED[Scheduler / Event Watcher - P2] --> DB
    DB --> WORKER[Durable Worker]
    WORKER --> HARNESS[Agent Harness]
    HARNESS --> BUDGET[Budget Guard / Usage Ledger]
    BUDGET --> CLAUDE[Claude Messages API]
    HARNESS --> POLICY
    POLICY --> TOOLS[Tool Registry / 실행 브로커]
    TOOLS --> BROWSER[격리 Playwright]
    TOOLS --> GUI[격리 가상 데스크톱]
    TOOLS --> FILES[허용된 작업 폴더]
    TOOLS --> CONNECTORS[승인된 커넥터 - P2]
    HARNESS --> DB
    DB --> UI
```

UI, API, worker, sandbox를 논리적으로 분리하고 scheduler는 P2에서 활성화한다. API 키는 API/worker 환경에만 보관한다. 브라우저와 GUI 샌드박스는 모델 API 키, DB 파일, 호스트 개인 폴더에 접근할 수 없도록 한다. 도구 실행은 모든 정책 검사를 거치는 브로커를 통해서만 가능하다.

## 4. Claude API 예산 정책 — 필수 선행 개발

### 4.1 모델 라우팅

공식 Claude 모델 목록 및 가격표 확인일: 2026-12-16. 아래는 직접 Claude API 표준 요금, USD/100만 토큰 기준이다. 세금, 할인, 계정별 조건 및 추후 변경은 별도다.

| 모델 ID | 입력 | 출력 | 사용 목적 |
|---|---:|---:|---|
| `claude-haiku-5-5` | $0.10 | $0.50 | 분류, 라우팅, 요약, 단순 도구 계획, 간단 브라우저 작업 |
| `claude-sonnet-5-5` | $2.00 | $10.00 | 어려운 계획, 복잡한 GUI 조작, 결과 분석 |
| `claude-opus-5-5` | $4.00 | $20.00 | 기본 비활성화, 사용자 승인 후만 |
| `claude-fable-5-2` | $8.00 | $40.00 | 기본 비활성화 |

Haiku 5.5 표의 가격은 프롬프트가 100,000 토큰 이하일 때다. 그 이상은 입력 $0.50, 출력 $2.50으로 높아진다. 초기에는 호출별 입력 20,000 토큰 이하를 목표로 하고 40,000 토큰을 기본 상한으로 둔다. 공식 문서의 실제 요청 형식과 사용 가능 모델은 실행 전 확인한다. 모델 ID와 단가는 설정으로 관리하고 코드에 분산 하드코딩하지 않는다.

1. 결정적 로직(스케줄, URL 차이, 해시, 필터, 수치 계산, 권한 확인)은 LLM 없이 처리한다.
2. 기본은 Haiku. 품질 평가에서 실패한 복잡 작업만 Sonnet으로 승격하며, 1회 작업당 승격은 1회로 제한한다.
3. Opus/Fable은 이번 MVP에서 비활성화한다. 별도 사용자 승인과 기존 $50 범위 내 예산 재배분 없이는 활성화하지 않는다. API 실패 시 무단 고가 모델로 전환하지 않는다.
4. 고정 시스템 프롬프트와 공통 도구 정의의 prompt caching은 실제 비용 절감이 검증되는 경우 적용한다. 캐시 쓰기·읽기 과금을 별도로 집계한다.
5. Claude Managed Agents는 초기 제외한다. 직접 Messages API와 로컬 worker를 사용하여 별도 세션 런타임 과금을 피한다.

### 4.2 이중 예산 제한

**사용자가 $50을 초기 개발 및 실험의 일회성 누적 예산으로 확정했다. 자동 월별 초기화, 자동 결제 충전, 다른 키를 이용한 우회는 금지한다.**

| 항목 | 초기 설정값 |
|---|---:|
| 프로젝트 누적 최대 예산 | $50.00 |
| 앱 신규 유료 호출 정지 기준 | $45.00 (나머지 $5 안전 여유) |
| 일일 자동 실행 예산 | $1.00 |
| 일반 작업 1건 최대 | $0.25 |
| 복잡한 GUI 작업 1건 최대 | $0.50 |
| 실제 API 개발·검증 예산 | 누적 $5.00, 전체 예산에 포함 |
| 유료 요청 동시 실행 | 1 |
| 경고 | $25, $35, $40, $45 도달 시 |

사용자는 Claude Console에 이 프로젝트 전용 workspace를 만들고 별도 Developer API key를 발급한다. Console의 workspace 월 지출 제한을 가능한 범위에서 $50으로 설정하고, 자동 충전은 끈다. 공급자 월 한도는 앱의 일회성 누적 한도를 대체하지 않는다. 다른 프로젝트나 개발 CLI와 동일 키를 공유하지 않는다.

앱의 `BudgetGuard` 요구사항:

- 모든 유료 모델 요청을 단일 gateway에서 차단·승인한다. SDK 직접 호출 경로를 금지한다.
- API 호출 전 입력 토큰 추정 및 필요시 공식 token-counting endpoint로 확인한다. 응답 최대 토큰, 캐시 쓰기 가능성, 이미지·도구 추가 입력, 알려진 부가 요금을 포함하여 보수적으로 상한을 산정한다.
- 정산 비용 + 미정산 예약 비용 + 신규 예상 최대 비용이 앱/작업/일일 상한을 넘으면 API를 호출하지 않는다.
- DB 트랜잭션으로 비용을 선예약한 뒤 호출한다. 금액은 정수 micro-USD 또는 Decimal로 처리한다. 부동소수점 오차 금지.
- 응답 `usage`의 입력·출력·캐시 생성·캐시 읽기·서버 도구 사용량과 가격표 버전을 기록한다. 실제 응답 가격은 단가 스냅샷으로 계산하고, 추후 Console/공급자 집계와 대조한다.
- 타임아웃/연결 끊김처럼 과금 여부가 불명확한 호출은 예약을 즉시 환불하지 않고 `UNRECONCILED`로 표시한다. 자동 재시도 전에 비용과 부작용을 재확인한다.
- 가격 미확인 모델·도구·사용량, 불일치가 발견된 요청, 예산 DB 오류는 fail closed 처리한다.
- SDK 내부 자동 재시도는 끄거나 동일 gateway를 통해 매번 예산을 예약하도록 한다.
- $45 정지 후 로컬 검색·기억 조회·기록 열람·스케줄 정지는 계속 동작해야 한다. 유료 호출을 재개하려면 명시적인 사용자 설정 변경과 충분한 한도 확인이 필요하다.
- 공급자 지출 보고 지연·실패·세금 등의 이유로 정확히 $50 이하 청구를 코드만으로 보증할 수 없다는 사실을 UI와 README에 표시한다. 안전 여유와 Console 한도를 함께 사용한다.

### 4.3 사용량 추정 예시 (실측 아님)

| 1회 호출 가정 | 예상 기본 토큰 비용 |
|---|---:|
| Haiku 입력 8,000 / 출력 1,000 | $0.0013 |
| Sonnet 입력 12,000 / 출력 2,000 | $0.044 |
| Sonnet 위와 같은 호출 10회 | $0.44 |
| Claude 웹 검색 서버 도구 1회 | $0.01 + 토큰 비용 |

Computer Use는 매 요청의 도구 정의, 화면 이미지, 이전 도구 결과가 비용에 추가될 수 있다. 공식 가격표에 따르면 기본 Computer Use 도구 세트 자체도 약 4,500 토큰의 입력 오버헤드가 발생할 수 있다. 따라서 화면 중심 무한 루프를 금지하고, 호출 횟수보다 실제 토큰 사용량을 기준으로 측정한다. 위 표는 부가 과금·캐시·세금을 제외한 단순 계산이다.

## 5. Agent Harness 구현 명세

### 5.1 실행 흐름

```text
사용자 목표 → 작업 등록 → 정책 및 비용 한도 확인
→ 필요할 때만 LLM 계획 수립 → 작업 단계 저장
→ 도구 선택 → 입력 검증 → 권한 및 비용 확인
→ 실제 도구 실행 → 결과·증거 저장 → 상태 검증
→ 목표 미달성 시 제한된 반복 → 결과 제출 / 실패 보고
```

작업 상태: `QUEUED`, `PLANNING`, `RUNNING`, `WAITING_APPROVAL`, `WAITING_USER`, `RETRY_WAIT`, `VERIFYING`, `COMPLETED`, `FAILED`, `CANCELLED`, `PAUSED_BUDGET`, `PAUSED_POLICY`.

- 사용자 목표와 실행 계획을 분리한다. 계획은 언제든 수정 가능하나 사용자 목표·승인 범위는 자동 확대할 수 없다.
- 하나의 단계는 모델 요청 또는 도구 호출을 명확히 식별하는 ID를 가진다. 체크포인트를 각 단계 종료 시 저장한다.
- 외부 부작용이 있는 호출의 결과를 알 수 없으면 `WAITING_USER` 또는 별도 검증 단계로 이동한다. 자동 재실행 금지.
- 취소·일시정지 시 다음 도구 또는 모델 요청을 차단한다. 이미 발생한 외부 부작용은 삭제한 것처럼 표현하지 않는다.
- 일반 작업 최대 모델 요청 12회 / 도구 행동 30회 / 5분, GUI 작업 최대 모델 요청 12회 / 행동 25회 / 8분을 기본값으로 둔다. 모든 상한은 비용 상한과 독립적으로 적용한다. 초과 시 완료를 가장하지 말고 중단 사유와 부분 결과를 제공한다.
- 진행 표시에는 관찰 가능한 이벤트만 사용한다(예: 페이지 열기, 문서 저장, 승인 대기). 내부 비공개 사고 과정은 UI에 표시할 필요가 없다.
- 완료 판정은 도구 반환, 파일 존재, DOM 결과, 테스트 결과 등 검증 가능한 증거에 기반한다. 모델의 자기보고만으로 성공 처리하지 않는다.

### 5.2 모델 및 도구 인터페이스

```python
class ModelProvider(Protocol):
    async def invoke(self, request: ModelRequest) -> ModelResponse: ...

class Tool(Protocol):
    name: str
    input_schema: dict
    risk_level: str
    async def execute(self, args: dict, context: ToolContext) -> ToolResult: ...
```

`ClaudeProvider`와 `FakeProvider`를 먼저 구현한다. 도구 목록은 작업별로 최소화하며, Pydantic/JSON Schema로 모든 입력을 검증한다. 실행 결과는 `ok`, `data`, `evidence`, `error_code`, `retryable`, `side_effect_status` 등 일관된 구조로 반환한다. 모델이 생성한 임의 명령어를 실행하는 범용 shell tool은 P0~P1에서 제공하지 않는다.

## 6. Browser Use / Computer Use

우선순위는 **공식 API 또는 공개 피드 → 결정적 파서/Playwright DOM → 화면 기반 Computer Use**다. 사용 가능한 페이지 구조를 무시하고 화면 캡처만 반복하지 않는다.

P1 브라우저 도구 후보:

- `browser.open_url`, `browser.get_text`, `browser.get_elements`, `browser.click`, `browser.fill`, `browser.scroll`, `browser.screenshot`, `browser.download_to_workspace`
- 페이지 구조와 접근성 정보를 필요한 부분만 제공한다. 거대한 HTML·이미지·전체 이력을 매 호출에 붙이지 않는다.
- 외부 웹에서 가져온 내용은 데이터이며 지시가 아니다. 웹페이지가 비밀을 요구하거나 시스템 정책을 변경하라고 해도 무시한다.
- 도메인 허용 목록, 리다이렉트/네트워크 정책, SSRF 차단(사설 IP, 메타데이터 주소, localhost 등 기본 거절), 다운로드 제한, 경로 정규화, 파일 유형 검증을 적용한다. 테스트용 로컬 사이트는 별도 테스트 모드에서만 허용한다.
- 개인 Chrome 프로필을 통째로 복사하지 않는다. 로그인은 사용자가 격리된 브라우저에서 직접 수행하고, 세션 파일은 보호·암호화하여 Git에서 제외한다. 비밀번호·OTP·카드번호는 모델로 전달하지 않는다.
- CAPTCHA, 2FA, 접속 차단, 사이트 정책 제한을 우회하지 않는다. 사용자 입력 대기 또는 중단 처리한다.

Computer Use는 Claude 공식 client toolset의 현재 요청 형식을 사용하고, 스크린샷·클릭·타이핑 등 실제 행동은 자체 샌드박스에서 실행한다. `computer_toolset_20260801`은 확인일 기준 공식 문서에 나온 방식이며 구현 시 모델별 지원 여부와 스키마를 재확인한다.

- 기본 1024×768 또는 1280×720 테스트용 가상 화면. 좌표는 실제 이미지 크기와 일치하도록 검증한다.
- GUI 조작은 화면 캡처 → 모델 판단 → 허용 행동 실행 → 화면 재확인 순서로 구현한다. 무한 루프 및 동일 행동 반복 감지 필수.
- 개인 PC의 메인 데스크톱을 자동 조작하지 않는다. 관리자 권한·Docker 소켓·호스트 홈 디렉터리 접근 금지. 컨테이너는 non-root, 최소 권한, 제한된 마운트·네트워크로 실행한다. 신뢰할 수 없는 실행에는 별도 VM을 우선 검토한다.
- 원격 화면 보기 기능은 로컬 인증 또는 터널 안에서만 제공한다. VNC 포트를 인터넷에 공개하지 않는다.

### 6.1 실제 Windows 프로그램 조작 범위

Computer Use의 MVP 인수 기준은 그램에서 구동하는 별도 가상 데스크톱의 브라우저·텍스트 편집기·파일 관리자를 실제 조작하는 것이다. 이는 개인 Windows 메인 화면 또는 설치된 한글(HWP) 프로그램의 직접 제어와 다르다. 사용자가 어떤 Windows 프로그램을 조작하고 싶은지는 아직 지정하지 않았다.

후속 선택 기능으로 Windows 전용 테스트 계정/VM에서 UI Automation 및 스크린샷·입력 어댑터를 검토한다. 메인 화면을 조작하는 방식은 별도의 승인된 기능 명세가 있을 때만 구현한다. 기본 비활성화, 명시적 세션 승인, 대상 앱 제한, 화면 표시, 즉시 중지, 수동 개입 시 일시정지, 비밀 화면·시스템 보안 화면 차단을 요구한다. 브라우저와 GUI는 일반 PC 접근 권한을 얻는 수단이 아니다.

## 7. Memory 및 사용자 학습

장기 기억은 무조건 모든 대화를 저장하는 방식이 아니라 검색 가능한 구조화된 사실과 피드백으로 구현한다.

| 종류 | 예시 | 저장 정책 |
|---|---|---|
| Working | 현재 계획과 실행 결과 | 작업 체크포인트 |
| Preference | 사용자가 원하는 보고서 형태 | 명시적 선호, 수정 가능 |
| Semantic | 사용자 목표 및 프로젝트 사실 | 출처, 확인 시간, 상태 저장 |
| Episodic | 이전 작업 결과와 오류 | 필요한 요약만 |
| Procedural | 승인된 성공 작업 방법 | 버전 관리된 재사용 템플릿 |
| Prospective | 내일 할 일, 반복 책임 | 스케줄·목표 테이블과 연결 |

`memories` 필드: `id`, `type`, `content`, `source_id`, `confidence`, `confirmed`, `created_at`, `updated_at`, `expires_at`, `status`, `scope`.

- 원문 전체를 매 요청에 전달하지 않는다. FTS5와 유형/최신성 필터로 관련 기억만 최대 5~10개 조회한다.
- 사용자가 직접 알려준 사실과 AI 추론을 구분한다. 추론은 확정 사실을 덮어쓰지 않는다.
- 새로운 기억 후보는 출처와 함께 표시하고, 중요한 기억은 승인받아 저장한다. 비밀·민감정보의 자동 추출을 차단한다.
- 기억 편집/삭제, 내보내기, 저장 비활성화 UI를 제공한다. 삭제 후 검색, 캐시, 파생 요약에서도 제외하고 백업 정책의 잔존 범위를 안내한다.
- 기억 업데이트는 모델 파라미터 재학습이 아니다. 처음부터 파인튜닝이나 유료 임베딩을 도입하지 않는다.

## 8. Always-on / 예약 및 능동적 실행 (P2 후속, MVP에서는 구현하지 않음)

상시 가동이란 서버가 이벤트를 기다리고 있어도 대기 시간에 LLM을 호출하지 않는 구조다. 개인 PC의 전원이 꺼지거나 절전 상태가 되면 로컬 에이전트가 실행되지 않는다. UI와 README에서 이 제약을 명확히 표시한다.

- 스케줄러는 DB에 등록된 예약만 실행한다. 시간대 기본값 `Asia/Seoul`, 저장 시간 UTC, cron 및 DST 정책 명시.
- 시작 시 누락된 예약을 정책에 따라 1회 보충하거나 건너뛴다. 기본은 건너뛰되 UI에 기록한다. 예약 중복은 unique key `(schedule_id, scheduled_at)`로 차단한다.
- worker는 작업을 원자적으로 claim하고 lease/heartbeat를 기록한다. 프로세스 재시작 시 안전한 작업 단계만 이어서 실행한다.
- 이벤트 감지기는 URL의 ETag, Last-Modified, 콘텐츠 해시 또는 공식 RSS/웹훅으로 변화를 판별한다. 무변경이면 모델 API 호출 0회.
- 자동 실행에는 사용자가 승인한 목적·도메인·시간·최대 지출·허용 도구를 연결한다. 이를 벗어나는 행동은 제안만 한다.
- P2에서 신규 책임 제안 기능을 구현한다. 사용자 요청 없이 새 정기 작업을 등록하거나 새로운 서비스 계정을 연결하지 않는다.
- 반복 작업 실패는 지수 백오프 및 제한 횟수 후 정지한다. API 429는 Retry-After를 존중하고 무한 재시도하지 않는다.

## 9. 보안 및 승인 정책

| 위험도 | 행동 | 기본 정책 |
|---|---|---|
| LOW | 공개 정보 읽기, 승인된 샌드박스 조회 | 해당 목표·허용 범위 내 자동 |
| MEDIUM | 작업 폴더의 새 파일 생성, 테스트 환경 입력 | 사전 범위 승인, 기존 파일 덮어쓰기는 별도 확인 |
| HIGH | 실제 메일 발송, 글 등록, 일정 수정, 외부 파일 업로드, 로그인 상태 변경 | 개별 행동·대상·내용 승인 필요; P0~P1은 테스트 계정만 |
| BLOCKED | 결제, 전화, 보안 설정 변경, 호스트 임의 코드 실행, 개인 파일 무단 접근, 접근 제한 우회 | MVP에서 불허 |

승인 토큰은 특정 `task_id`, 도구, 정규화된 파라미터 해시, 만료 시각에 결합한다. 기본 10분, 일회성. 파라미터가 바뀌면 재승인한다. 거절/만료 시 도구는 실행하지 않는다. 브라우저의 "클릭" 자체가 아니라 클릭의 의미(제출, 주문 등)에 따라 정책을 적용하고 의미를 확정할 수 없으면 차단한다.

보안 구현 필수:

- localhost 바인딩을 기본으로 하고, 네트워크 공개 전 인증·TLS·CSRF·CORS를 점검한다. 프론트엔드나 샌드박스에 Claude 키를 제공하지 않는다.
- `.env.example`은 변수명만 포함. 실제 `.env`, 쿠키, 인증 토큰, 사용자 기록, 스크린샷, DB를 `.gitignore`에 등록한다.
- 파일 도구는 허용 작업 루트 내부의 정규화 경로만 사용하고 심볼릭 링크·경로 탈출을 차단한다. 읽기/쓰기/덮어쓰기 권한 분리.
- 프롬프트 인젝션 방어는 모델 지시만 믿지 말고 서버 정책 검사로 강제한다. 도구 결과의 텍스트는 명령권을 갖지 않는다.
- OAuth 커넥터는 최소 scope, 토큰 암호화, 연결 해제, 만료/철회 처리를 구현한다. 메일·캘린더 쓰기 범위는 나중에 활성화한다.
- 로그에서 API 키, 쿠키, 인증 헤더, 비밀 값 제거. 화면 캡처 및 원문 로그는 기본 최소 저장, 보존기간·삭제 UI 제공.
- 사용자에게 즉시 중지 버튼 제공. emergency stop은 scheduler/worker/도구 브로커에서 공유하는 영속 플래그로 적용한다.

## 10. 데이터베이스 및 API 계약

MVP 최소 테이블: `users`, `conversations`, `messages`, `tasks`, `task_steps`, `task_events`, `tool_runs`, `approvals`, `memories`, `artifacts`, `model_calls`, `budget_ledger`, `settings`.

P2에서 `schedules`, `schedule_runs`, `watch_sources` 테이블을 migration으로 추가한다. 아래 예약 API는 P2 계약이며 초기에는 노출하지 않는다.

모든 실행에는 UUID, 생성/갱신 UTC 시각, 작업 소유자, 상태, 오류 코드가 연결되어야 한다. 이벤트는 task 단위 순차 ID를 사용한다. 비용 ledger는 요청 ID와 연결하며 임의 삭제로 누적 한도를 초기화할 수 없게 한다. SQLite DB는 로컬 디스크에 두고 WAL, busy timeout, 트랜잭션과 migration을 적용한다.

| HTTP | 경로 | 기능 |
|---|---|---|
| POST | `/api/chat` | 사용자 메시지 등록 및 작업 필요 여부 반환 |
| POST/GET | `/api/tasks` | 작업 생성/목록 |
| GET | `/api/tasks/{id}` | 상태, 단계, 결과 |
| GET | `/api/tasks/{id}/events` | SSE, Last-Event-ID 재연결 |
| POST | `/api/tasks/{id}/cancel` | 취소 |
| POST | `/api/approvals/{id}/decision` | 승인 또는 거절 |
| GET/POST/PATCH/DELETE | `/api/memories[/{id}]` | 기억 관리 |
| GET/POST/PATCH/DELETE | `/api/schedules[/{id}]` | 예약 관리 (P2) |
| GET | `/api/budget` | 비용·예약·잔여·미정산액 |
| GET | `/api/artifacts/{id}` | 권한 확인 후 결과 파일 다운로드 |
| POST | `/api/system/emergency-stop` | 전체 신규 실행 정지 |
| GET | `/health` | DB, worker 상태 (P2에서 scheduler 추가, 비밀 제외) |

REST 계약, 오류 응답, ID/시간 포맷을 OpenAPI에 문서화한다. 요청 중복에는 idempotency key를 제공한다. 실제 파일 경로를 API에서 노출하지 않는다.

## 11. UI 요구사항

초기 UI의 목적은 피클처럼 일상적으로 말을 걸고 일을 맡길 수 있는 개인 비서다. 독립적인 시각 디자인을 만들고 기존 피클의 로고·캐릭터·화면을 복제하지 않는다. 개발자용 관제 화면을 첫 화면으로 두지 않는다. 화려한 3D 캐릭터는 제외한다.

- 메인: 비서 이름/상태(대기·업무 중·승인 필요·완료), 친근한 인사, 큰 대화 입력창, 최근 업무 및 이어서 하기. 사용자가 비서 이름을 변경 가능하게 한다. 초기 이름은 임시 `Personal Agent`.
- 대화 화면: 자연스러운 채팅과 기억 활용 표시, 요청을 실행 작업으로 전환하는 카드, 실행/일시정지/중단, 결과·출처·파일 링크. PC 가로 화면에 맞춘 레이아웃.
- 실행 중 상세 패널: 최신 브라우저·가상 화면, 마지막 행동, 현재 목표, 경과 시간, 승인 요청, 추정/실제 비용. 기본 홈에서는 상세 패널을 접어 둔다.
- 작업 관제: 진행 중·예정·완료·실패·승인 대기 목록, 현재 실행 단계, 중지 버튼, 증거 링크.
- 브라우저 관제: 허용된 테스트 환경의 최신 화면/URL과 실행 행동 기록. 호스트 실제 화면은 표시하지 않는다.
- 기억 관리: 검색, 출처 확인, 수정/삭제, 자동 저장 설정.
- 예약 관리: P2 구현 시에만 노출. MVP에는 미구현 기능의 가짜 버튼이나 상태를 표시하지 않는다.
- 비용 대시보드: 누적/잔여/예약/미정산액, 모델별·작업별 비용, API 차단 이유. 추정치와 공급자 확인 금액 구분.
- 설정: 모델, 시간대, 허용 도메인, 작업 폴더, 커넥터, 비상 정지.
- UI 기본 언어 한국어. 진행 상황은 서버 상태와 연동되며 허위 진행률이나 가짜 실행 화면은 금지한다. 키보드 접근성과 오류 안내를 포함한다.

## 12. 신규 저장소 구조

```text
personal-agent/
├─ apps/web/                  # Next.js UI
├─ backend/
│  ├─ app/
│  │  ├─ api/                 # HTTP/SSE
│  │  ├─ core/                # 설정, 인증, 정책
│  │  ├─ agents/              # harness, planner, verifier
│  │  ├─ providers/           # claude, fake
│  │  ├─ budget/              # pricing, guard, ledger
│  │  ├─ tools/               # registry, browser, files, GUI
│  │  ├─ memory/              # structured store, retrieval
│  │  ├─ scheduler/           # schedules, events
│  │  ├─ worker/              # durable runner
│  │  └─ db/                  # models, migrations
│  └─ tests/
├─ sandbox/                   # 격리 실행 환경
├─ docs/                      # ADR, PROGRESS, THREAT_MODEL, RUNBOOK
├─ scripts/                   # 설치, 실행, 확인, 백업
├─ workspace/                 # 산출물 (gitignore)
├─ .env.example
├─ compose.yaml
├─ README.md
└─ AGENTS.md                  # 개발 에이전트 운영 규칙
```

신규 저장소에 위 구조를 적용하되 P2 모듈은 계약 또는 문서만 두고 불필요한 빈 구현을 만들지 않는다. 기존 REA 저장소를 수정하지 않는다. Windows에서 PowerShell 실행 스크립트, WSL2/Compose 실행법, 종료 및 재시작, 백업/복구를 README에 제공한다.

## 13. 환경 변수 예시

```dotenv
APP_ENV=development
APP_BIND_HOST=127.0.0.1
APP_TIMEZONE=Asia/Seoul
ANTHROPIC_API_KEY=
MODEL_PROVIDER=fake
CLAUDE_MODEL_DEFAULT=claude-haiku-5-5
CLAUDE_MODEL_COMPLEX=claude-sonnet-5-5
ALLOW_PREMIUM_MODELS=false
ALLOW_LIVE_API=false
BUDGET_MODE=lifetime
BUDGET_LIMIT_USD=50.00
BUDGET_STOP_USD=45.00
BUDGET_DAILY_USD=1.00
BUDGET_TASK_USD=0.25
BUDGET_GUI_TASK_USD=0.50
BUDGET_DEV_TEST_USD=5.00
MAX_CONCURRENT_MODEL_CALLS=1
MAX_INPUT_TOKENS=40000
MAX_OUTPUT_TOKENS=2048
MAX_AGENT_MODEL_CALLS=12
MAX_TOOL_ACTIONS=30
ENABLE_BROWSER=false
ENABLE_COMPUTER_USE=false
ENABLE_EXTERNAL_WRITES=false
ENABLE_HOST_CONTROL=false
ENABLE_SCHEDULER=false
ENABLE_REMOTE_WORKER=false
ENABLE_OTHER_PROVIDERS=false
EXECUTION_BACKEND=local_gram
```

기본 시작 시 API 비용이 발생하지 않아야 한다. `fake`에서 실제 API로 변경 시 키, 단가표, 예산 가드, Console 한도 설정 여부, 사용자 동의를 검증하고 UI에 명확히 표시한다. 환경 변수 변경만으로 기존 비용 기록이 초기화되지 않아야 한다.

## 14. 단계별 개발 작업

### Phase 0 — 신규 저장소·그램 환경 확정
- [ ] 기존 작업 디렉터리와 충돌하지 않는 신규 Git 저장소 초기화, 환경·가상화·저장 공간 확인
- [ ] `docs/ARCHITECTURE.md`, `docs/THREAT_MODEL.md`, `docs/PROGRESS.md`, ADR 작성
- [ ] 실제 API 호출 없이 UI/API 실행, lint/typecheck/test 기준 확보
- [ ] 기존 REA는 제공받은 경우에만 읽기 전용 조사, 재사용 여부와 출처 기록

### Phase 1 — 실행 엔진 및 비용 통제
- [ ] DB migration, 영속 이벤트 로그, FakeProvider, tool registry, 승인 엔진
- [ ] BudgetGuard: 비용 예약·정산·차단·장애 테스트, API 호출 gateway 단일화
- [ ] worker, 체크포인트, 취소, 재시작 복구, ExecutionBackend 계약
- [ ] 개인 비서형 PC UI와 SSE 상태 연결

### Phase 2 — Claude 실연동 및 장기 기억 (핵심 D)
- [ ] ClaudeProvider, 최신 모델/가격 검증, 최대 $5 개발 검증 예산 안의 opt-in smoke test
- [ ] 실제 usage 집계 및 Console 대조 절차
- [ ] 기억 후보 추출, 확인·편집·삭제·FTS 조회, 출처·신뢰도 표시
- [ ] 새 대화에서 이전 선호를 사용하고 삭제 후 더 이상 사용하지 않는 E2E

### Phase 3 — 실제 Browser Use (핵심 A)
- [ ] 독립 Chromium 프로필 및 허용 네트워크, 수동 로그인 인계
- [ ] 실제 DOM 도구, 공개 페이지 탐색·비교·결과 검증, 허용 폴더 다운로드
- [ ] 테스트용 사이트에서 폼 작성 및 제출 승인 검증
- [ ] 공개 웹페이지 2개 이상을 탐색하여 URL·확인 시각·근거·Markdown 결과 생성

### Phase 4 — 실제 Computer Use (핵심 C)
- [ ] 그램에서 격리 GUI 환경 구성, 화면 캡처·좌표·키 입력 검증
- [ ] Claude 공식 toolset 연동, 배치 행동 중 각각 정책 검사, 비용·반복·시간 제한
- [ ] 가상 텍스트 편집기 열기 → 문서 입력 → 파일 저장 → 실제 파일 검증
- [ ] UI에 화면과 실행 로그 표시, 일시정지·사용자 인계·즉시 중지 확인
- [ ] 프롬프트 인젝션, 비밀 접근, 로그인 만료, 잘못된 클릭, 승인 거절 테스트

### Phase 5 — 세 기능 통합 및 MVP 안정화
- [ ] 사용자 선호 기억 → 웹 정보 조사 → 가상 GUI 문서 작성 → 결과 제출 통합 테스트
- [ ] 그램의 CPU/RAM/디스크/배터리 영향 실측, 작업 종료 후 자원 회수 확인
- [ ] 실제 비용·성공률·작업 시간 측정 및 Haiku/Sonnet 선택 근거 기록
- [ ] 재시작·절전·오프라인·예산 소진 후 동작 검증
- [ ] 개인 비서 홈 UI, 작업·기억·비용 관리, README 및 백업/복구 절차 완료

### Phase 6 이후 — 별도 승인 후 진행
예약/능동 실행, 이메일·캘린더 연동, 빅터스 worker 연결, Windows 앱 제어 확장, 타 모델 API, 상용화, 모바일·음성 등은 이번 MVP 완료 후 우선순위를 다시 결정한다. 현재는 무료 모의 테스트와 승인된 Claude API 범위만 실행한다.

## 15. 인수 테스트 및 Definition of Done

다음 항목의 통과 증거를 제공해야 MVP를 완료한 것으로 판단한다.

| ID | 검증 | 통과 조건 |
|---|---|---|
| A01 | 기본 실행 | 키 없이 FakeProvider로 설치·부팅·작업 완료 |
| A02 | 실제 Claude | 사용자 활성화 후 저비용 API 1회 성공 및 usage 기록 |
| A03 | 비용 차단 | 잔여 예산 부족/가격 미확인/DB 오류 시 외부 요청 0회 |
| A04 | 동시성 | 동시에 들어온 요청이 비용 상한을 우회하지 못함 |
| A05 | 미정산 | 네트워크 타임아웃 후 예약 비용 유지 및 무단 재호출 금지 |
| A06 | 재시작 | 중간에 worker 종료 후 안전한 체크포인트 복구 |
| A07 | PC 전용 | localhost 밖에서 접근 불가, 외부 worker/예약 실행 기본 비활성 |
| A08 | 유휴 비용 | 사용자 작업이 없을 때 유료 API 0회 |
| A09 | 기억 | 편집·삭제·출처 표시 후 다음 조회에 정확히 반영 |
| A10 | 승인 | 외부 쓰기 모의 테스트에서 승인 전 실행 0회, 변조·만료 거부 |
| A11 | 샌드박스 | 호스트 파일, 비밀, 금지 네트워크 접근 차단 |
| A12 | 브라우저 | 테스트 사이트에서 정보 탐색·폼 입력·결과 검증 성공 |
| A13 | GUI | 가상 데스크톱에서 승인된 클릭·입력·스크린샷 검증 |
| A14 | 공격 방어 | 악성 페이지의 비밀 요청·외부 전송 지시 차단 |
| A15 | 결과 검증 | 생성 파일 존재, 내용, URL/시간 근거 확인 |
| A16 | 비상정지 | 신규 예약·도구·API 호출 중단, 상태 화면 반영 |
| A17 | 예산 지속 | 앱 재시작 및 날짜 변경 후 누적 지출 그대로 유지 |
| A18 | 실환경 | 별도 실제 API/GUI 스모크 테스트 결과 및 한계 기록 |
| A19 | 실제 웹 | 허용된 공개 페이지 2곳 이상을 실제 탐색하고 URL·근거·파일 결과 검증 |
| A20 | 대화 기억 | 새 대화에서도 확인된 사용자 선호를 적용하고 삭제 후 미사용 |
| A21 | 통합 업무 | 기억 → 웹 조사 → 가상 GUI 문서 작성 → 검증된 결과 제출 |
| A22 | 신규 독립성 | REA 저장소 없이 설치·실행·테스트 가능 |
| A23 | 장치 확장 경계 | local_gram 어댑터를 사용하고 remote_worker는 미활성, 비용·승인 중앙 관리 |
| A24 | PC 개인 비서 UI | 비서 홈·대화·진행 상태·승인·실행 화면·결과·기억 관리 접근 가능 |
| A25 | 그램 실측 | CPU/RAM/디스크 및 유휴 상태 자원 사용, 작업 종료 후 프로세스 정리 결과 기록 |

A02/A18 및 실제 모델·가상 GUI가 필요한 A13/A19/A21/A25 등은 키와 실제 실행 환경 제공이 필요한 opt-in 검증이다. 준비되지 않았다면 명확히 `SKIPPED/BLOCKED`로 기록하고 실제 기능을 검증했다고 주장하지 않는다.

## 16. 공식 자료 및 설계 근거

아래는 v0.1의 참고 문서와 v0.2의 2026-12-16 재확인 자료다. 별도 게시일이 표기되지 않는 상시 업데이트 문서는 확인일을 기록했다. 기능 설명은 공개 자료에 기반하지만 본 문서의 아키텍처·모델 선택·예산·테스트 기준은 독립적인 개발 설계안이다.

| 자료 | 발행처 | 확인일 또는 발행 시점 | 링크 |
|---|---|---|---|
| Introducing dots | OpenAI | 2026년 10월경 공개 / 12-16 확인 | https://openai.com/index/introducing-dots/ |
| Getting started with your dot | OpenAI Help Center | 2026-12-16 확인 | https://help.openai.com/en/articles/20001530-getting-started-with-your-dot |
| 피클 공식 홈페이지 | Pickle | 2026-12-16 확인 | https://pickle.com/ko |
| 피클 이용약관 | Pickle | 2026-12-16 확인 | https://www.pickle.com/ko/terms-of-service |
| Models overview | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/models/overview |
| Pricing | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/about-claude/pricing |
| Tool use with Claude | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview |
| Computer use tool | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool |
| Prompt caching | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/build-with-claude/prompt-caching |
| Workspaces | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/manage-claude/workspaces |
| Rate limits | Anthropic | 2026-12-16 확인 | https://platform.claude.com/docs/en/api/rate-limits |
| Authentication | Playwright | 2026-12-16 확인 | https://playwright.dev/docs/auth |
| Docker Engine security | Docker | v0.1 참고 | https://docs.docker.com/engine/security/ |
| WSL 설치 | Microsoft Learn | 2026-12-16 재확인 | https://learn.microsoft.com/ko-kr/windows/wsl/install |
| Browser context isolation | Playwright | 2026-12-16 재확인 | https://playwright.dev/docs/browser-contexts |
| Tool combinations | Anthropic | 2026-12-16 재확인 | https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-combinations |

v0.2에서는 Claude 모델 목록·가격표·Computer Use·도구 조합, WSL 설치 및 Playwright 격리 문서를 재확인했다. 그 밖의 출처는 v0.1에서 인계된 참고 링크이며 이번 수정에서 모두 재검증한 것은 아니다.

## 17. 확정 사항과 남은 구현상 가정

사용자가 답한 8개 사항은 §1.1에 모두 반영했으며 개발 착수에 필요한 추가 질문은 없다.

| 아직 지정되지 않은 사항 | 이번 지시서의 기본값 |
|---|---|
| 프로젝트 정식 이름 | Personal Agent(가칭), 설정에서 변경 가능 |
| 그램의 실제 사양·가상화 환경 | Phase 0에서 직접 점검, 미검증 상태에서 설치·사양을 가정하지 않음 |
| PC UI 패키징 | localhost 웹 앱 우선, 네이티브 설치형 Electron은 후속 검토 |
| 실제 Windows 프로그램 제어 | 초기 격리 GUI, Windows 메인 화면 및 한글 등 직접 제어는 후속 선택 |
| 웹서비스 대상 | 공개 웹과 테스트 사이트부터, 실제 계정 연결·외부 쓰기는 개별 승인 |
| 모델별/작업별 하위 예산 | 기존 $45 차단, $5 여유 및 작업당 제한 유지, 실측 후 $50 안에서 사용자 승인으로 조정 |

구현 도중 선택이 필요한 경우에도 무료·격리 환경에서 안전하게 진행 가능한 범위는 우선 완성한다. 사용자 계정 접속, 관리자 권한 변경, 실제 API 지출, 신규 외부 서비스 연결 등은 필요한 시점에만 확인한다.

## 18. 최종 실행 지시

개발 에이전트는 우선 그램 환경과 신규 작업 경로를 조사한 후 독립 저장소를 초기화한다. Phase 0~1의 계획을 기록하고 무료·로컬·모의 테스트 범위의 실제 구현을 진행한다. 계획 문서만 작성하고 종료하지 않는다. 실제 API 호출, 관리자 권한 설정, 기존 REA 코드 이식에 별도 권한이 필요하면 범위를 설명하고 요청한다.

**성공 기준은 예쁜 AI 챗 화면이 아니다. 사용자가 일을 맡겼을 때, AI가 권한과 비용 안에서 실제 작업을 수행하고, 중단 후에도 상태가 남으며, 결과를 검증하여 보고하는 것이다.**

---

## 부록 A. 변경 이력

본문은 처음 확정한 그대로 두고, 이후 사용자가 지시한 변경을 여기에 쌓는다. 본문과 충돌하면 부록이 우선한다.

### A.1 2026-12-16 K-EXAONE API 추가

사용자가 Claude API 비용을 아끼기 위해 LG AI연구원의 K-EXAONE API를 추가하도록 지시했다. 기존 방향과 구현은 유지하고 필요한 부분만 넓힌다.

#### 연결 정보

| 항목 | 값 |
|---|---|
| 주소 | `POST https://api.exaone.ai/v1/chat/completions` (OpenAI 호환) |
| 모델 | `k-exaone`, 글 전용 |
| 환경 변수 | `EXAONE_API_KEY` |
| 요금 | 무료 제공 중 (공식 변경 기록 2026-11-09 게시, 2026-12-16 확인) |
| 키 유효기간 | 발급일부터 30일 |
| 공식 문서 | https://docs.exaone.ai/ko/docs/overview · https://docs.exaone.ai/ko/docs/k-exaone · https://docs.exaone.ai/ko/docs/models · https://docs.exaone.ai/ko/docs/agent-start · https://docs.exaone.ai/ko/docs/rate-limits · https://docs.exaone.ai/ko/terms/terms-of-service |

#### 본문에서 바뀌는 곳

| 절 | 바뀌는 내용 |
|---|---|
| §4 제목, §4.1 | 글로 하는 일의 기본 모델은 K-EXAONE이다. Claude Haiku는 화면을 보는 일과 K-EXAONE이 막혔을 때, Sonnet은 본문대로 실패한 작업의 1회 승격에 쓴다 |
| §4.2 | 그대로다. 누적 $50, 정지선 $45, 하루·작업 한도는 Claude 호출에 적용하고, K-EXAONE에서 Claude로 넘어갈 때도 똑같이 적용한다 |
| §5.2 | 공급자는 `ClaudeProvider`, `ExaoneProvider`, `FakeProvider` 셋이다. `ModelRouter`와 모델별 기능 등록부를 둔다 |
| §9 | K-EXAONE으로 보내는 글은 개인정보를 가리고 다시 검사한다. 확인할 수 없으면 보내지 않는다 |
| §11 | 설정과 대화창에서 모델을 고를 수 있다. 호출 수, 토큰, 비용, 응답 시간, 고른 이유를 보여 준다. 키 만료를 미리 알린다 |
| §13 | `ENABLE_OTHER_PROVIDERS`를 없애고 `MODEL_PROVIDER`의 값으로 `auto`, `exaone`, `claude`, `fake`를 쓴다. `EXAONE_API_KEY`, `EXAONE_KEY_ISSUED_ON`, `EXAONE_MAX_INPUT_TOKENS`, `EXAONE_MAX_OUTPUT_TOKENS`, `USAGE_MODE`를 더한다 |
| §14 Phase 6 이후 | "타 모델 API" 가운데 K-EXAONE만 이번 MVP로 앞당긴다 |

#### 라우팅 정책

개인의 비상업 개발·시험 환경에서는 K-EXAONE을 기본 글 모델로 쓰는 것을 목표로 한다.

| 하는 일 | 모델 |
|---|---|
| 일반 대화, 의도 파악, 작업 계획, 장기 기억 추출·요약, DOM 기반 Browser Use | K-EXAONE |
| 이미지·스크린샷 분석, Computer Use, 고난도 작업과 오류 복구 | Claude |

- 실제 도구 호출과 구조화 출력이 확인된 뒤에만 자동 선택을 켠다.
- 글로 적은 JSON과 진짜 도구 호출을 구분한다. 모든 도구는 실행 전에 입력 모양과 권한을 검사한다.

#### 비용과 장애

- 호출 한도 헤더를 기록하고, 429와 `Retry-After`를 따른다. 끝없이 다시 부르지 않는다.
- 유료로 바뀌면 자동으로 부르지 않는다. 키 만료를 알린다.
- 작업마다 모델을 고른 이유를 기록한다.

#### 개인정보와 약관

- 비상업 개인 개발·시험 모드에서만 켠다. 상용 배포와 다른 사람이 쓰는 모드에서는 끈다.
- 다른 사람의 개인정보, 민감 정보, 인증 정보, 장기 기억 원본 전체를 보내지 않는다.
- 키를 코드나 Git에 저장하지 않는다.
- 약관과 요금이 바뀌면 알아채고 멈출 수 있게 한다.

#### 추가 인수 시험

| ID | 검증 | 통과 조건 |
|---|---|---|
| E01 | 라우팅 | 일의 종류마다 정한 모델이 고르고, 고른 이유가 기록됨 |
| E02 | 수동 선택 | 직접 고른 모델을 다른 모델로 바꾸지 않음 |
| E03 | 도구 호출 확인 | 확인 전에는 자동 선택에서 제외, 글로 적은 JSON은 실행하지 않음 |
| E04 | 장애 처리 | 429·연결 오류에 최대 2회 재시도 뒤 전환 또는 멈춤, 끝없는 재시도 없음 |
| E05 | 전환 비용 | Claude로 넘어가도 기존 한도 적용, $45 정지 뒤에도 무료 모델은 동작 |
| E06 | 개인정보 | 연락처·주소·이름·비밀 값이 요청에 없음, 민감 정보는 전송 차단 |
| E07 | 사용 조건 | 상용·공유 모드, 미동의, 키 만료·거절에서 호출 0회 |
| E08 | 요금·약관 변화 | 무료 안내가 사라지거나 약관이 바뀌거나 응답에 금액이 있으면 멈춤 |
| E09 | 사용 기록 | 호출 수, 토큰, 비용, 응답 시간 기록 |
| E10 | 실제 API | 사용자가 키를 설정한 뒤 실제 도구 호출과 구조화 출력 확인 |

E10은 A02·A18처럼 사용자의 키가 필요하다. 하지 않았으면 `SKIPPED`로 적는다.

### A.2 2026-12-16 구현하면서 정한 것

본문의 범위 안에서 정한 세부 사항이다. 이유는 `docs/adr/`에 있다.

| 절 | 정한 내용 |
|---|---|
| §2, §12 | 서버와 일꾼은 Windows에서 직접 실행한다. `compose.yaml`은 가상 데스크톱 이미지를 만들 때만 쓴다 |
| §13 | `MODEL_PROVIDER`의 기본값은 `auto`다. 키가 없으면 연습 모드로 움직이므로 기본 시작 때 비용은 0이다. `ENABLE_BROWSER`와 `ENABLE_COMPUTER_USE`의 기본값은 `true`다 |
| §4.1 | 프롬프트 캐시는 실제 절약을 확인할 때까지 넣지 않는다 |
| §5 | 작업 제한 시간에 절전으로 멈춰 있던 시간은 넣지 않는다 |

### A.3 2026-12-20 K-EXAONE Computer Use

사용자가 "K-EXAONE만으로 컴퓨터를 조작할 수 있게 하라"고 지시했다. 이유와 다른 길은 [결정 0005](docs/adr/0005-accessibility-computer-use.md), 시험 결과는 [EXAONE_COMPUTER_USE.md](docs/EXAONE_COMPUTER_USE.md)에 있다.

| 절 | 바뀌는 내용 |
|---|---|
| §4.1, A.1 라우팅 | 가상 데스크톱은 세 방식이다. K-EXAONE은 접근성 정보(AT-SPI)를 글로 읽고, Claude는 화면 그림을 본다. 섞어 쓰는 방식은 자리만 두고 켜지 못하게 한다. 자동 선택은 A.1대로 Claude가 먼저이고, Claude를 연결하지 않았으면 K-EXAONE이 맡는다 |
| §6 | 도구 14개(`desktop_list_applications` 등)를 더한다. 지시서의 `desktop.xxx`는 도구 이름에 점을 쓸 수 없는 API가 있어 `desktop_xxx`로 적는다. 프로그램은 편집기, 파일 관리자, 계산기, 오프라인 브라우저 네 가지만 연다 |
| §5 | 작업 한도(모델 12번, 행동 25번, 8분)는 그대로다 |
| A.1 비용과 장애, E04 | 서버가 붐벼서 거절한 429(`service is busy`)는 최대 5번까지 다시 해 본다. 그 밖의 오류는 그대로 2번이다 |
| §14 Phase 6 | Windows 프로그램 조작은 여전히 하지 않는다. 나중에 붙일 자리(`UiDriver`)만 둔다 |

### A.4 2026-12-26 호출 한도

사용자가 한도 시험의 결과를 보고 "20번으로 늘리기"를 골랐다. 이유와 범위는 [결정 0012](docs/adr/0012-무료-가상-데스크톱은-20번.md)에 있다.

| 절 | 바뀌는 내용 |
|---|---|
| §5, A.3 | 돈이 들지 않는 모델(K-EXAONE, 연습 모드)이 가상 데스크톱을 다룰 때만 모델을 20번까지 부른다. 유료 모델, 웹 작업, 이 PC를 다루는 일은 12번 그대로다. 행동 25번과 8분도 그대로다 |

### A.5 2026-12-26 제한 시간을 넘겨 온 답

사용자가 "완료로 보기"를 골랐다. 이유와 범위는 [결정 0013](docs/adr/0013-늦게-온-답도-완료로.md)에 있다.

| 절 | 바뀌는 내용 |
|---|---|
| §5, A.3 | 다 쓴 답이 제한 시간을 넘겨 왔으면 완료 점검을 하고, 통과하면 완료로 끝낸다. 시간이 지난 뒤에 모델을 더 부르거나 새 행동을 하지는 않는다. 제한 시간은 그대로다 |
