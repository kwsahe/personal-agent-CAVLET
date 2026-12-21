# Personal Agent

이 PC에서 일하는 개인 비서입니다. 말을 걸면 대답하고, 일을 맡기면 웹페이지를 직접 읽거나 격리된 가상 데스크톱에서 프로그램을 다뤄 파일로 결과를 냅니다. 내 취향은 기억해 두었다가 다음 일에 씁니다.

지금 되는 일과 안 되는 일은 이렇습니다.

| 되는 일 | 아직 안 되는 일 |
|---|---|
| 대화, 기억하기·고치기·지우기 | 예약 실행, 먼저 말 걸기 |
| 공개 웹페이지 읽기와 비교, 파일 내려받기 | 이메일·일정 연결 |
| 직접 로그인해 둔 사이트 읽기 | 이 PC의 실제 프로그램과 바탕화면 조작 |
| 가상 데스크톱에서 문서 쓰고 저장하기 | 다른 PC(빅터스)로 일 넘기기 |
| 맡긴 일 잠시 멈추고 직접 조작하기 | 다른 사이트에 글 쓰기·보내기 (기본으로 꺼 두었습니다) |

결제, 송금, 전화, CAPTCHA 풀기는 하지 않습니다. 글 보내기는 `.env`의 `ENABLE_EXTERNAL_WRITES=true`로 켤 수 있고, 켜도 보낼 때마다 내용을 보여 드리고 승인을 받습니다.

AI 모델 키가 없으면 **연습 모드**로 움직입니다. 연습 모드는 정해진 규칙으로 답하기 때문에 대화는 단순하지만, 브라우저와 가상 데스크톱은 실제로 동작합니다.

## 준비물

- Windows 11
- [Python 3.12](https://www.python.org/downloads/)
- [Node.js 22 이상](https://nodejs.org/)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (가상 데스크톱을 쓸 때만)
- 빈 공간 약 3GB. 프로그램과 브라우저가 1.7GB, 가상 데스크톱이 1.3GB입니다.

## 설치

저장소를 받아 그 폴더로 들어갑니다. 비공개 저장소라 권한이 있는 GitHub 계정으로 로그인되어 있어야 합니다.

```powershell
git clone https://github.com/kwsahe/personal-agent-CAVLET.git
```

```powershell
cd personal-agent-CAVLET
```

설치는 한 번만 하면 됩니다. 관리자 권한은 필요 없습니다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Docker Desktop이 꺼져 있으면 가상 데스크톱만 건너뜁니다. 나중에 켜고 같은 명령을 다시 실행하면 이어서 준비합니다. 다시 실행해도 기록과 설정은 그대로 있습니다.

## 켜기와 끄기

`start.cmd`를 두 번 누르면 비서가 켜지고 브라우저에 <http://127.0.0.1:8321>이 열립니다.

끌 때는 함께 열린 검은 창을 닫거나 그 창에서 `Ctrl+C`를 누릅니다. 하던 일이 있으면 다시 켰을 때 마지막 단계부터 이어 갑니다. 모델을 부르는 도중에 꺼졌다면 비용이 나갔는지 알 수 없으므로 멈춰 두고 여쭙니다.

비서는 이 PC 안에서만 움직입니다. **PC가 꺼지거나 절전 상태면 일하지 않습니다.** 오래 걸리는 일을 맡겼다면 노트북을 덮지 마세요. 절전에서 깨어나면 하던 일을 이어 갑니다.

## AI 모델 연결하기

키는 이 폴더의 `.env` 파일에만 적습니다. 채팅창이나 Git에 붙여 넣지 마세요. 고친 뒤에는 비서를 껐다 켜야 적용됩니다.

### K-EXAONE (무료, 글 전용)

1. <https://docs.exaone.ai/ko/docs/overview>의 안내에 따라 API 키를 발급합니다. 키는 30일 뒤 만료됩니다.
2. `.env`의 `EXAONE_API_KEY=` 뒤에 키를 적고, `EXAONE_KEY_ISSUED_ON=`에 발급일을 적습니다(예: `2026-12-16`). 만료 7일 전부터 화면에서 알려 드립니다.
3. 비서를 다시 켜고 설정 화면에서 이용 조건을 확인한 뒤 연결 확인을 누릅니다. 도구 사용이 실제로 되는 것이 확인되어야 자동 선택에 들어갑니다.

K-EXAONE은 혼자 쓰는 비상업 용도에서만 켜집니다. 다른 사람에게 제공하거나 사업에 쓴다면 `.env`에서 `USAGE_MODE=commercial`로 바꿔 주세요. 그러면 K-EXAONE을 쓰지 않습니다.

### Claude (유료)

1. [Claude Console](https://platform.claude.com/)에서 이 비서만 쓰는 작업 공간(workspace)을 만들고 새 키를 발급합니다.
2. 그 작업 공간의 월 지출 한도를 $50로 정하고 자동 충전을 끕니다.
3. `.env`에 `ANTHROPIC_API_KEY=`와 `ALLOW_LIVE_API=true`를 적습니다.
4. 비서를 다시 켜고 설정 화면에서 유료 사용을 허락합니다.

### 어떤 모델이 일하나요

기본값은 자동입니다. 글로 하는 일은 K-EXAONE이 맡고, 화면을 보는 일과 어려운 일은 Claude가 맡습니다. Claude를 연결하지 않았으면 가상 데스크톱도 K-EXAONE이 맡습니다. 이때는 화면을 그림이 아니라 글로 읽어 다루므로 돈이 들지 않는 대신 [할 수 있는 일](docs/EXAONE_COMPUTER_USE.md)이 조금 다릅니다. 왜 그 모델이 골라졌는지는 작업마다 기록에 남습니다. 설정이나 대화창에서 모델을 직접 고르면 앱이 마음대로 바꾸지 않습니다.

## 비용

Claude에 쓸 수 있는 돈은 통틀어 $50이고, 달이 바뀌어도 다시 채워지지 않습니다. 앱은 $45에서 유료 호출을 멈춥니다. 하루 $1, 일반 작업 하나에 $0.25, 가상 데스크톱 작업 하나에 $0.50도 넘지 않습니다.

> 앱만으로 실제 청구액이 $50 이하라고 보증할 수는 없습니다. 공급자의 집계가 늦거나 실패할 수 있고 세금이 붙을 수도 있습니다. 위의 Console 한도를 꼭 함께 설정해 주세요.

호출 도중 연결이 끊기면 앱은 그 호출에 돈이 나간 것으로 칩니다. Console에서 실제 금액을 확인해 비용 화면에서 고칠 수 있습니다.

## 내 정보가 가는 곳

- 대화, 기억, 작업 기록, 결과 파일은 이 PC의 `data`와 `workspace` 폴더에 있습니다.
- 모델에게는 지금 하는 일에 필요한 글과, 관련 있는 기억 최대 8개를 보냅니다.
- K-EXAONE에는 연락처·주소·이름을 이름표로 바꿔 보내고, 비밀번호·주민등록번호·카드번호는 지웁니다. 건강 정보처럼 민감한 내용이나 로그인해 둔 사이트의 내용이 있으면 아예 보내지 않습니다. 다만 "김철수 씨"처럼 호칭이 붙은 이름은 알아보지만 호칭 없는 이름은 놓칠 수 있습니다.
- Claude에는 이름표 처리를 하지 않습니다. 비밀번호와 인증번호 입력칸은 어떤 모델도 다루지 않습니다.
- 작업 화면 그림은 7일 뒤 자동으로 지웁니다. 설정 화면에서 바로 지울 수도 있습니다.

## 백업과 되돌리기

비서가 켜져 있어도 백업할 수 있습니다. `backups` 폴더에 파일이 생깁니다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1
```

되돌릴 때는 비서를 먼저 끕니다. 파일 이름은 실제 것으로 바꿔 주세요.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1 -Restore backups\personal-agent-20261216-220214.zip
```

- 되돌리기 전 기록은 `data\before-restore-…` 폴더에 그대로 남습니다.
- Claude에 쓴 돈은 줄어들지 않습니다. 백업 뒤에 쓴 금액도 장부에 옮겨 적습니다.
- API 키와 사이트 로그인은 백업에 들어 있지 않습니다. 되돌린 뒤에는 모델 사용 허락과 로그인을 다시 해야 합니다.
- **지운 기억과 화면 그림도 예전 백업 파일에는 남아 있습니다.** 완전히 없애려면 그 백업과 `before-restore` 폴더도 지우세요.

## WSL2와 Docker Compose

화면, API, 일꾼은 Windows에서 바로 실행합니다. Compose는 가상 데스크톱 이미지를 만들 때만 씁니다. Docker Desktop이 WSL2에서 돌아가므로 WSL을 따로 설정할 필요는 없습니다.

```powershell
docker compose build sandbox
```

가상 데스크톱은 작업마다 새로 켜지고 끝나면 지워집니다. WSL 안에서 비서 자체를 실행하는 방법은 시험하지 않았습니다.

## 코드 구조

화면은 Next.js로 만들어 정적 파일로 뽑고, FastAPI 서버가 그 파일과 API를 함께 내줍니다. 일은 서버가 띄운 일꾼 프로세스 하나가 차례로 처리하고, 기록은 SQLite에 남깁니다. 웹페이지는 Playwright로, 가상 데스크톱은 Docker 컨테이너로 다룹니다.

| 폴더 | 들어 있는 것 |
|---|---|
| `apps/web` | 화면 (Next.js, React, TypeScript) |
| `backend/app/agents`, `worker` | 작업을 단계별로 진행하고 결과를 점검하는 부분 |
| `backend/app/budget` | 비용 한도와 장부. 모든 모델 호출이 여기를 지납니다 |
| `backend/app/providers` | Claude, K-EXAONE, 연습 모드 연결과 모델 고르기 |
| `backend/app/tools` | 브라우저, 가상 데스크톱, 파일 도구 |
| `backend/app/memory` | 기억 저장과 찾기 |
| `backend/tests` | 시험 |
| `sandbox` | 가상 데스크톱 이미지 |
| `scripts` | 설치, 시작, 검사, 백업 |
| `docs` | 구조, 결정 기록, 위협과 방어, 진행 상황 |

## 코드 검사

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```

실제 모델 API는 부르지 않습니다. 브라우저·가상 데스크톱·인터넷 없이 빠르게 보려면 `-Quick`을 붙입니다.

## 더 읽을거리

- [문제가 생겼을 때](docs/RUNBOOK.md)
- [구조](docs/ARCHITECTURE.md), [결정 기록](docs/adr/), [위협과 방어](docs/THREAT_MODEL.md)
- [진행 상황과 시험 결과](docs/PROGRESS.md)
- [개발 지시서](Personal_Agent_개발지시서_v0.2.md), [코드를 고치는 에이전트를 위한 규칙](AGENTS.md)
