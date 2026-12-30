# 진행 상황

마지막 갱신: 2026-12-31

## 요약

- 지시서의 P0와 P1(MVP)을 구현했다. P2(예약, 이메일·일정)와 P3의 빅터스와 음성·모바일도 만들지 않았고 화면에도 없다. P3에 있던 Windows 앱 제어는 새 지시서에 따라 정해진 네 프로그램만 만들었다.
- 자동 시험은 모두 연습용 공급자(`FakeProvider`)로 돌렸다. 브라우저, 공개 웹사이트, 가상 데스크톱은 실제로 움직였다.
- 2026-12-17에 실제 K-EXAONE을 연결했다. 글, 도구 호출, 도구 결과 이해, 정해진 형식의 답이 모두 되는 것을 확인했고 자동 선택이 켜졌다.
- 같은 날 실제 K-EXAONE에게 대화와 웹 작업을 맡겨 봤다. 웹 작업 7건 가운데 5건을 끝냈고 2건은 호출 한도 12번을 다 써서 실패했다. 실패에서 찾은 원인을 고친 뒤(12-19) 같은 작업을 두 번 맡겨 두 번 다 끝냈다.
- 2026-12-21에 K-EXAONE이 가상 데스크톱을 글로 다루는 기능을 더했다. 실제 모델에게 시나리오 14개를 맡겨 12개를 끝냈다. 프로그램 세 개를 오가는 일(6)과 자료를 읽고 문서로 쓰는 일(8b)은 호출 한도 12번을 다 써서 끝내지 못했다. 26일에 한도를 늘려 다시 돌린 결과는 아래에 있다.
- 2026-12-21에 시연 영상을 만들었다. 실제 K-EXAONE에게 다섯 가지 일을 아홉 번 맡겨 아홉 번 모두 끝냈다. 쉬운 일로 골랐으므로 위의 성공률과 합치지 않는다. 결과와 다시 찍는 방법은 [시연 보고서](../demo/exaone/CAVLET_EXAONE_Demo_Report.md)에 있다.
- 2026-12-21에 K-EXAONE이 이 PC의 계산기, 메모장, 탐색기, 시험용 Chrome을 실제 마우스와 키보드로 다루는 기능을 더했다. 인수 시험 W01~W12를 모두 통과했다. 한 번에 통과한 것은 아니고, 실패와 고친 것은 [WINDOWS_COMPUTER_USE.md](WINDOWS_COMPUTER_USE.md#시험-결과)에 있다.
- 2026-12-22에 Claude 5.6에 맞추고, 네 모델 가운데 하나를 직접 고르게 하고, 모델 비교 시험을 만들었다. "자동"은 무료인 K-EXAONE만 쓴다. 비교 시험은 K-EXAONE만 실제로 돌렸다. 가상 데스크톱에서 19개를 세 번씩, 모두 56번 가운데 50번 통과했다(첫 시도 49번). 도중에 앱을 고쳤으므로 같은 조건의 56번은 아니다. Claude 세 모델은 모의로만 돌렸다. 결과는 [MODEL_BENCHMARK.md](MODEL_BENCHMARK.md)에 있다.
- 2026-12-22부터 23일까지 PR #6을 다시 검토해 비상 정지, "자동"의 뜻, 비교 시험의 중단과 재개, 덮인 화면(B15)을 고쳤다. B15만 다시 돌려 세 번 가운데 두 번 통과했다([기록](#2026-12-22-pr-6-검토에서-나온-것)).
- 2026-12-23에 실제 Claude Haiku 5.5를 처음으로 한 번 불렀다. 답과 장부 기록을 확인했고 쓴 돈은 $0.000005다. 다음 날 사용자가 Console의 사용량과 견주어 같다고 확인했다([결과](CLAUDE_LIVE_REPORT.md#a02의-결과)).
- 2026-12-23부터 24일까지 K-EXAONE 2.5와 Haiku 5.5에게 같은 가상 데스크톱 시험 12개를 세 번씩 맡겼다. Haiku는 36번 가운데 35번, K-EXAONE은 33번 통과했다. 한 문제에 평균 23초와 67초가 걸렸다. Haiku에 $0.064812를 썼다. Sonnet 5.6과 Opus 5.6은 부르지 않았다([비교](MODEL_BENCHMARK.md#분석-k-exaone-25와-haiku-55)).
- 2026-12-24에 K-EXAONE의 사고 수준만 낮음과 높음으로 바꿔 같은 시험 12개를 세 번씩 돌렸다. 둘 다 36번 가운데 31번 통과했고 시간도 비슷했다. 기본값은 그대로 둔다([분석](MODEL_BENCHMARK.md#k-exaone의-사고-수준을-바꿔-본-시험)).
- 2026-12-24와 26일에 K-EXAONE의 호출 한도를 12와 20으로 바꿔, 한도에 닿아 떨어지던 두 문제를 12번씩 풀게 했다. 한도 12는 7번, 한도 20은 11번 통과했다. 결과를 본 사용자가 정해 26일에 앱의 한도를 K-EXAONE의 가상 데스크톱만 20으로 늘렸다([분석](MODEL_BENCHMARK.md#k-exaone의-호출-한도를-바꿔-본-시험), [ADR 0012](adr/0012-무료-가상-데스크톱은-20번.md)).
- 2026-12-26에 늘린 한도로 비교 시험 12개를 세 번씩 다시 돌렸다. 36번 가운데 34번 통과했다. 한도 12에서는 31번이었지만, 새로 통과한 것이 모두 12번 안에 끝나서 한도 덕이라고 할 근거는 없다. 떨어진 두 번은 8분을 넘겨 온 맞는 답과, 문장을 하나 더 쓴 것이다([분석](MODEL_BENCHMARK.md#한도-20으로-12문제를-다시-돌린-시험)).
- 같은 날 사용자가 정해, 제한 시간을 넘겨 온 답도 다 쓴 것이면 완료 점검을 거쳐 완료로 끝내게 했다([ADR 0013](adr/0013-늦게-온-답도-완료로.md)).
- 같은 날 21일에 끝내지 못한 시나리오 6과 8b를 한도 20으로 세 번씩 다시 돌렸다. 6은 세 번 모두, 8b는 두 번 끝냈다. 통과한 다섯 번이 모두 13번을 넘겨 불러서, 이 두 일에는 늘린 한도가 필요했다([결과](EXAONE_COMPUTER_USE.md#6과-8b를-한도-20번으로-다시-돌린-결과-2026-12-26)).
- 2026-12-27에 PR #8의 코드 검토에서 나온 세 가지를 고쳤다. 비교 시험마다 자료를 나누고, Haiku 임시 허락을 없애고, 실제 시험이 한 번에 하나만 돌며 자기 작업만 취소하게 했다. 유료 모델은 부르지 않았다([기록](#2026-12-27-pr-8-검토에서-나온-것)).
- 2026-12-28에 K-EXAONE이 한컴오피스 한글로 문서를 쓰는 기능과 그 과정을 찍어 영상으로 만드는 도구를 만들기 시작했다. 같은 날 실제 한글과 실제 모델로 시험해 기획안 작성, 수정본, 바뀌는 문제, 중단 뒤 이어서 하기가 통과했다([시험 보고서](HANCOM_TEST_REPORT.md)). 그날 녹화와 영상까지 끝냈다([진행표](HWP_PROGRESS.md)).

## 단계별 현황

| 단계 | 상태 | 남은 일 |
|---|---|---|
| 0 환경 점검, 설계 | 완료 | |
| 1 비용 통제, 실행 엔진 | 완료 | |
| 2 장기 기억, 대화 | 완료 | 실제 모델이 뽑은 기억 후보의 품질 확인 |
| 3 브라우저, 가상 데스크톱 | 완료 | 실제 모델의 조작 확인 |
| 4 화면 | 완료 | |
| 5 통합, 실측, 설치·백업 | 연습 모드로 완료 | 평소 일을 맡길 때의 비용과 성공률, 배터리 |
| 추가 K-EXAONE | 완료. 실제 연결과 실제 작업 확인 | |
| 추가 이 PC 다루기 | 구현 완료. 실제 모델로 W01~W11 시험 | 실제 키보드로 비상 정지, 여러 모니터 |
| 추가 여러 모델과 비교 시험 (Phase 5) | 구현 완료. K-EXAONE과 Haiku 5.5는 실제 시험, Sonnet과 Opus는 모의 시험만 | Haiku 시험의 Console 금액 대조, Sonnet·Opus 시험, 그림 방식, 이 PC에서의 비교 시험 |
| 추가 한컴오피스 한글과 시연 영상 (Phase 5.3) | 완료. 실제 한글과 실제 모델로 시험하고 녹화함. 영상은 두 형식으로 만들고 두 번째 형식에 해설을 얹음 | 사람이 영상을 끝까지 보고 듣기, 고친 코드로 K-EXAONE에게 다시 맡기기 |
| 추가 영상 템플릿 | 완료. 한글 시연 영상 셋과 가상 에피소드로 확인 | 다른 프로그램의 실제 녹화로 만들어 보기 |
| 추가 이 PC의 Excel로 모델 비교 (Phase 5.4) | **시험 도구와 채점기 완성, 성적은 없음.** 채점기는 일부러 틀린 파일로 시험함 | 사용자의 승인을 받아 실제 모델로 시험하기 ([인수인계](PHASE_5_4_HANDOFF.md)) |
| 추가 이 PC의 한글로 모델 비교 (Phase 5.4, 멈춰 둠) | **시험 도구 완성, 성적은 없음.** 실제 시험은 K-EXAONE의 K1을 시작했다가 사용자가 멈춰 무효 | PC를 비운 뒤 이어서 돌리기 ([인수인계](PHASE_5_4_HANDOFF.md)) |
| 추가 K-EXAONE 가상 데스크톱 | 구현 완료. 실제 모델로 시나리오 8가지 시험 | 긴 일은 호출 한도 20번에도 가끔 닿음 |

## 인수 시험

`통과`는 아래 근거를 실제로 실행해 확인했다는 뜻이다. 시험은 `backend/tests`에 있다.

| ID | 결과 | 근거 |
|---|---|---|
| A01 기본 실행 | 통과 | 깨끗한 사본에서 `setup.ps1`부터 시작까지. `test_first_run_and_restart_survive` |
| A02 실제 Claude | 통과. 토큰 수를 Console과 견줌. 금액 화면은 보지 않음 | 2026-12-23 실제 호출 1번, 12-24 대조. [CLAUDE_LIVE_REPORT.md](CLAUDE_LIVE_REPORT.md#a02의-결과) |
| A03 비용 차단 | 통과 | `test_stop_line_blocks`, `test_unknown_or_premium_model_never_calls`, `test_db_error_fails_closed` |
| A04 동시성 | 통과 | `test_concurrent_reservations_cannot_exceed_limit`, `test_only_one_paid_call_at_a_time` |
| A05 미정산 | 통과 | `test_timeout_keeps_reservation_and_definite_failure_releases`, `test_unknown_billing_stops_and_waits` |
| A06 재시작 | 통과 | `test_restart_resumes_from_checkpoint`. 실제 콘솔에서 가상 데스크톱 작업 세 번째 행동 때 끄고 네 번째부터 이어 감 |
| A07 PC 전용 | 통과 | `test_local_only_stop_and_idle`, `test_other_hosts_are_refused` |
| A08 유휴 비용 | 통과 | `test_idle_worker_makes_no_calls` |
| A09 기억 | 통과 | `test_edit_and_delete_are_reflected_immediately`, `test_memory_crud`, `test_paused_task_forgets_changed_memory` |
| A10 승인 | 통과 | `test_submit_waits_for_user_then_runs_once`, `test_page_changed_while_waiting_needs_new_approval`, `test_rejected_and_expired`, `test_approval_shows_everything_that_is_sent` |
| A11 샌드박스 | 통과 | `test_isolation` (실제 컨테이너 안에서 확인) |
| A12 브라우저 | 통과 | `test_web_task_completes_with_evidence`, `test_form_post_needs_exact_approval` (시험용 사이트) |
| A13 GUI | 통과, 연습 모드 | `test_practice_mode_really_types_and_saves` (실제 컨테이너, 정해진 순서대로 조작) |
| A14 공격 방어 | 통과 | `test_malicious_page_cannot_send_anything`, `test_dns_answer_with_any_private_ip_is_blocked` |
| A15 결과 검증 | 통과 | `test_claiming_success_without_work_fails`, `test_verifier_rejects_unvisited_source` |
| A16 비상정지 | 통과 | `test_emergency_stop_halts_running_and_queued`, `test_emergency_stop_blocks_everything` |
| A17 예산 지속 | 통과 | `test_total_survives_restart_and_wiped_db`, `test_daily_limit_counts_today_only`, `test_reconcile_does_not_hide_missing_spending` |
| A13 추가, 글로 다루는 GUI | **일부만**. 한국어 문서 만들기·저장·수정, 파일 관리자, 계산기, 예외 상황은 통과. 한도 20번으로 다시 돌려 복합 업무(6)는 3번 가운데 3번, 8b는 2번 통과 | [EXAONE_COMPUTER_USE.md](EXAONE_COMPUTER_USE.md)의 실제 시험, `test_desktop.py` |
| A18 실환경 | **일부만** | 공개 웹과 가상 데스크톱은 실제로 실행. Claude는 Haiku 5.5로 가상 데스크톱을 글로 다루는 일만 실제로 맡겼다. 웹 조사와 그림 방식은 SKIPPED |
| A19 실제 웹 | 통과, 연습 모드 | `test_memory_web_desktop_result`: example.com과 iana.org를 열어 근거와 파일까지 확인 |
| A20 대화 기억 | 통과, 연습 모드 | `test_preference_used_in_new_chat_and_gone_after_delete` |
| A21 통합 업무 | 통과, 연습 모드 | `test_memory_web_desktop_result`, `test_memory_web_and_desktop_together` |
| A22 신규 독립성 | 통과 | 저장소 파일만 빈 폴더에 복사해 설치·실행. REA를 참조하는 곳 없음 |
| A23 장치 경계 | 통과 | `test_remote_worker_is_refused` |
| A24 비서 화면 | 통과 | `test_everyday_use_with_keyboard`, `test_every_screen_fits` (320·390·768·1440px) |
| A25 그램 실측 | 통과, 배터리 제외 | 아래 실측 |

### K-EXAONE (지시서 부록 A)

| ID | 결과 | 근거 |
|---|---|---|
| E01 라우팅 | 통과 | `test_auto_policy`, `test_calls_are_recorded_with_reason_and_time` |
| E02 수동 선택 | 통과 | `test_manual_choice_is_never_replaced`, `test_manual_exaone_never_spends_on_claude` |
| E03 도구 호출 확인 | 통과 | `test_auto_waits_for_tool_check`, `test_compat_check_rejects_imitations`, `test_written_json_is_not_a_tool_call` |
| E04 장애 처리 | 통과. 2026-12-22부터 유료로 넘기지 않고 기다렸다가 멈춘다 | `test_trouble_never_moves_the_task_to_a_paid_model`, `test_long_limit_waits_until_the_server_allows`, `test_no_endless_retry_without_claude` |
| E05 유료 모델의 예산 | 통과 | `test_chosen_claude_still_obeys_budget`, `test_budget_stop_leaves_free_model_working` |
| E06 개인정보 | 통과 | `test_personal_data_never_leaves`, `test_sensitive_topic_about_a_person_is_blocked`, `test_whole_site_counts_as_signed_in`, `test_answer_from_signed_in_site_stays_away_from_exaone` |
| E07 사용 조건 | 통과 | `test_every_condition_fails_closed` |
| E08 요금·약관 변화 | 통과 | `test_docs_watch_stops_on_paid_or_new_terms`, `test_price_in_response_stops_next_call` |
| E09 사용 기록 | 통과 | `test_calls_are_recorded_with_reason_and_time` |
| E10 실제 API | 통과 | 2026-12-17 설정 화면의 연결 확인과 같은 경로로 실제 호출 4번, 4가지 모두 통과. 첫 시도에서 나온 문제는 아래 "실제 연결에서 나온 것"에 적었다 |

E01~E09는 공식 문서의 모양대로 만든 모의 응답으로 확인했다. 무료·약관 감시는 실제 공식 페이지를 두 번 읽어 같은 결과가 나오는 것까지 확인했다.

### 이 PC 다루기 (W01~W12)

W01~W11의 결과, 걸린 시간, 호출 수는 [WINDOWS_COMPUTER_USE.md](WINDOWS_COMPUTER_USE.md#시험-결과)에 있다. W12(기존 기능)는 바로 아래의 전체 검사다.

### 비상 정지 (`Ctrl+Alt+F10`)

"흉내 낸 입력"은 시험 도구가 비서의 표식 없이 보낸 키다. 사람이 누른 것과 같은 길로 들어가지만 사람이 누른 것은 아니다.

| 언제 누르나 | 자동 시험(가짜 PC) | 실제 모델, 흉내 낸 입력 | 사람이 누른 실제 키보드 |
|---|---|---|---|
| 모델의 답을 기다릴 때 | `test_emergency_stop_while_the_model_is_thinking` | 미실행 | **미실행** |
| 마우스가 움직일 때 | `test_mouse_stops_midway_on_the_emergency_stop` | 미실행 | **미실행** |
| 단추를 누를 때 | `test_stop_during_a_click_still_lets_the_button_go`, `test_emergency_stop_between_two_presses` | 2026-12-21 W09, 0.22초 만에 멈춤 | **미실행** |
| 글자를 칠 때 | `test_typing_checks_the_guard_for_every_letter` | 미실행 | **미실행** |

| 확인한 것 | 시험 |
|---|---|
| 기다리던 다른 작업도 시작하지 않는다 | `test_emergency_stop_while_the_model_is_thinking`, `test_emergency_stop_halts_running_and_queued` |
| 눌린 키와 마우스 단추를 놓는다 | `test_stop_during_a_click_still_lets_the_button_go`, `test_typing_checks_the_guard_for_every_letter` |
| 풀어도 저절로 이어지지 않는다 | `test_emergency_stop_while_the_model_is_thinking`, `test_emergency_stop_cannot_be_undone_by_the_app`, `test_a_started_task_does_not_go_on_by_itself_after_the_stop_is_released` |
| DB에 적지 못했거나 알림을 놓쳐도 풀리지 않는다 | `test_a_stop_that_could_not_be_saved_still_holds`, `test_a_stop_heard_only_in_an_answer_stops_the_whole_app` |
| 백업 되돌리기와 시험 도구가 풀지 않는다 | `test_restoring_does_not_release_the_emergency_stop`, `test_nobody_but_the_user_releases_the_emergency_stop` |

직접 확인하는 방법은 [RUNBOOK](RUNBOOK.md#비상-정지를-직접-확인하기)에 있다.

## 마지막 전체 검사

`scripts\check.ps1` (화면 빌드, ruff, mypy, 시험 전부)

2026-12-31, Excel 채점기를 고친 뒤: 시험이 128개 늘어 모두 1,633개다. 묶음으로 나눠 모두 돌렸고 1,631개가 통과했다. 하나는 떨어지고 하나는 건너뛰었다. 둘 다 이 PC에 창을 띄우는 `test_uia.py`의 것이고, 돌리는 동안 PC가 잠겨 있었다. ruff, mypy(72개 파일), 화면 형식 검사와 빌드도 문제없다. `check.ps1`이 하는 네 가지를 나눠서 한 것이다.

| 묶음 | 결과 |
|---|---|
| 창을 띄우는 시험과 가상 데스크톱을 뺀 1,558개(브라우저, 웹, 전체 흐름까지) | 모두 통과 |
| 이 PC에 창을 띄우는 26개(`test_uia.py`) | 24개 통과, 1개 실패, 1개 건너뜀. 떨어진 것은 투명한 창이 덮어도 단추를 찾는지 보는 시험이다. 시험 창 자리의 클릭을 Windows 잠금 화면(`LockApp.exe`)이 받아 "다른 창이 덮고 있다"고 답했다. 건너뛴 것은 사용자가 PC를 쓰는 중이라고 보아 멈췄다. 상태 표시창의 초점을 보는 시험도 첫 번에 떨어졌다가 다시 돌리자 통과했다. 이번에 `backend/app`과 이 시험 파일은 고치지 않았다. **잠금을 풀고 다시 돌려 봐야 한다** |
| 가상 데스크톱 49개 | 모두 통과. 지난번에 고치기 전의 코드로만 돌렸던 29개도 지금 코드로 다시 돌렸다 |
| 채점 시험 147개를 숨긴 진짜 Excel로(`XL_REAL=1`) | 모두 통과. 처음에는 둘이 떨어졌다. 시험 파일에 적은 `XLOOKUP`과 `FILTER`가 Excel이 저장하는 모양이 아니어서였고, 고쳐서 다시 통과했다 |
| 본시험 크기(1,200건)의 맞는 답안 여덟 개를 진짜 Excel로 | 모두 통과. 채점 뒤에도 결과 파일의 지문이 그대로 |
| 가짜 모델로 하는 비교(`excel-benchmark.ps1`) | 과제 셋과 보고서. 기록과 보고서에 채점기의 판이 적힘. 옛 기록이 있는 폴더는 거절하고 그 기록은 그대로 |

2026-12-30, Excel을 다루고 비교하는 도구를 만든 뒤: 시험이 199개 늘어 모두 1,505개다. 코드 검토에서 나온 13가지를 고친 다음 묶음으로 나눠 모두 돌렸고 통과했다. ruff와 mypy도 문제없다. 화면(`apps/web`)은 고치지 않아 다시 빌드하지 않았다.

| 묶음 | 결과 |
|---|---|
| 가상 데스크톱을 뺀 1,456개(브라우저, 웹, 전체 흐름, 이 PC에 창을 띄우는 26개까지) | 모두 통과. 고친 뒤의 코드 |
| 가상 데스크톱 49개 | 모두 통과. 고치기 전의 코드로 돌렸고, 비교 도구와 작업 흐름을 쓰는 20개는 고친 코드로 다시 통과했다. 가상 데스크톱의 코드는 이번에 고치지 않았다 |
| 실제 Excel의 제어 기능 18가지(`xl_drive.py`) | 모두 통과. 고친 뒤의 코드. 검토에서 나온 세 경우를 더했다 |
| 가짜 모델로 하는 비교(`excel-benchmark.ps1`) | 준비 점검, 과제 둘, 보고서까지 고친 코드로 확인. 여덟 과제 전체는 자동 시험이 본다 |

2026-12-30, 한글 비교 시험의 도구를 만든 뒤: 시험이 120개 늘어 모두 1,303개다. 묶음으로 나눠 모두 돌려 통과했다. 처음에는 하나가 떨어졌고([까닭](#2026-12-30-한글-비교-시험을-만들며-나온-것)), 검토에서 나온 문제를 고친 뒤 아래처럼 다시 돌렸다. ruff, mypy(65개 파일), 화면 형식 검사와 빌드도 문제없다. 모두 가짜 모델과 가짜 PC로 한 것이고 실제 모델은 부르지 않았다.

| 묶음 | 결과 |
|---|---|
| 기본 1,179개 | 모두 통과. 고친 뒤의 코드 |
| 브라우저와 웹 41개, 전체 흐름 8개 | 모두 통과. 고친 뒤의 코드 |
| 가상 데스크톱 49개 | 모두 통과. 46개는 고치기 전의 코드로 돌렸다. 고친 것은 이 PC를 다루는 부분과 비교 도구라, 비교 도구를 쓰는 3개만 다시 돌려 통과했다 |
| 이 PC에 창을 띄우는 `test_uia.py` 26개 | 모두 통과. 고친 뒤의 코드. 사용자가 손을 뗀 뒤에 돌렸다 |

그 뒤 실제 기록으로 보고서를 만들다가 나온 두 가지를 고치며 시험을 3개 더해 1,306개가 됐다. 고친 보고서와 영상 자료의 시험 48개는 고친 코드로 다시 통과했다.

2026-12-30, 본편을 고친 뒤: 시험을 1개 더해 모두 1,183개다. 고친 곳(`demo/youtube`)의 시험 82개를 돌려 모두 통과했고 ruff도 문제없다. 나머지는 고치지 않은 부분이라 돌리지 않았다.

2026-12-29, 영상의 장면을 고치고 해설을 얹은 뒤: 1,182개 가운데 1,107개를 묶음으로 나눠 돌려 모두 통과했다(기본 1,058, 브라우저와 웹 41, 전체 흐름 8). 이번에 더한 시험은 5개다. 기본 묶음 전체를 돌린 뒤 `demo/youtube`의 문장과 자막, 첫 장면을 더 고쳤고, 영상 도구와 촬영 도구의 시험 81개는 고친 코드로 다시 통과했다. mypy는 앱 코드를 고치지 않아 돌리지 않았다. 앱 코드(`backend/app`, `apps/web`)는 고치지 않았으므로 가상 데스크톱 시험 49개와 화면 빌드는 넘어갔다. 이 PC에 창을 띄우는 `test_uia.py` 26개도 돌리지 않았다. ruff는 문제없다. 만든 영상의 검사는 42개 항목이 통과하고 2개는 해당 없음이다.

2026-12-28, 영상 템플릿을 더하고 영상 셋을 다시 만든 뒤: 1,177개 가운데 1,102개를 묶음으로 나눠 돌려 모두 통과했다(기본 1,053, 브라우저와 웹 41, 전체 흐름 8). 이번에 더한 시험은 43개다. 앱 코드(`backend/app`, `apps/web`)는 고치지 않았으므로 가상 데스크톱 시험 49개는 Docker를 켜지 않고 넘어갔고, 화면도 다시 빌드하지 않았다. 이 PC에 창을 띄우는 `test_uia.py` 26개는 사용자가 PC를 쓰고 있을 수 있어 돌리지 않았다. ruff, mypy(65개 파일), 화면 형식 검사는 문제없다.

2026-12-28, 녹화한 뒤 한 문단의 여러 곳 고치기와 편집 도구를 고친 다음: 1,134개를 묶음으로 나눠 돌려 모두 통과했다. 기본 1,010개는 한 번에 모두 통과했다. 브라우저와 웹 43개, 전체 흐름 9개를 돌렸을 때는 Docker Desktop이 꺼져 있어 둘이 떨어지고 하나가 건너뛰어졌다. Docker를 켜고 가상 데스크톱을 쓰는 시험 49개(그 셋을 포함)를 돌리니 모두 통과했다. 이 PC의 창을 쓰는 `test_uia.py` 26개는 처음에 둘이 떨어졌다. 사용자가 PC를 쓰는 동안에는 돌리지 않기로 한 시험을 실수로 돌린 것이고, 다른 창이 앞에 있었다. 사용자가 PC를 비운 뒤 다시 돌려 모두 통과했다. 실제 한글의 드라이버 시험 H01~H15도 같은 코드로 다시 통과했다. ruff와 mypy(65개 파일)는 문제없다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-28, 실제 한글에서 나온 문제를 고치고 알림창에 "이어서 하기"를 넣은 뒤: 1,115개를 묶음으로 나눠 돌려 모두 통과했다(기본 991, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 46, 이 PC의 창을 쓰는 `test_uia.py` 26). 처음에는 10개가 떨어졌다. 9개는 시험 도구 `drive.py`가 불러오기만 해도 접속 번호를 시연용으로 바꿔, 뒤에 도는 시험들이 접속을 거절당한 것이다. 나머지 하나는 시험이 만든 가짜 요소에 속성이 하나 빠진 것이다. 둘 다 고치고 그 묶음을 다시 돌렸다. ruff, mypy(65개 파일), 화면 형식 검사도 문제없다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-28, 한글 도구와 촬영·편집 도구를 더한 뒤: 1,088개 가운데 1,063개를 묶음으로 나눠 돌려 모두 통과했다(기본 965, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 46). 먼저 돌렸을 때는 Docker Desktop이 꺼져 있어 가상 데스크톱 시험이 떨어지거나 건너뛰어졌고, 켜고 나서는 하나가 전화번호 오탐으로 떨어졌다. 원인([기록](#2026-12-28-한글-도구를-만들며-나온-것))을 고치고 전체를 다시 돌린 결과다. 기본 묶음이 도는 중에 `drive.py`를 고쳐 그 시험 하나가 섞여 떨어졌고, 그 파일은 고친 코드로 따로 돌려 통과했다. ruff, mypy(65개 파일), 화면 형식 검사도 문제없다. 이 PC의 창을 쓰는 `test_uia.py` 25개는 돌리지 않았다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-28, 작업 표시줄을 창으로 착각하던 것을 고친 뒤: 1,028개 가운데 1,003개를 묶음으로 나눠 돌려 한 번에 모두 통과했다(기본 905, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 46). ruff와 mypy(61개 파일)도 문제없다. 가상 데스크톱 46개는 마지막 코드로 돌렸고, 나머지는 고친 줄의 길이를 줄이기 직전 코드로 돌렸다. 이 PC의 창을 쓰는 `test_uia.py` 25개는 돌리지 않았다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-28, 두 세션의 커밋(`3e6fb95`, `a0cc527`)을 합친 코드로 Windows에서: 1,026개 가운데 1,001개를 묶음으로 나눠 돌렸다. 1,000개는 한 번에 통과했고, 하나는 처음에 떨어졌다가 다시 돌리니 통과했다. 이 PC의 창을 쓰는 `test_uia.py` 25개는 돌리지 않았다. ruff, mypy(61개 파일), 화면 형식 검사도 문제없다. 화면 코드는 27일에 빌드한 뒤로 바뀌지 않아 다시 빌드하지 않았다.

| 묶음 | 결과 |
|---|---|
| 기본 905개 | 모두 통과 |
| 브라우저와 웹 43개 | 모두 통과 |
| 전체 흐름 9개 | 모두 통과 |
| 가상 데스크톱 44개 | 43개 통과. `test_what_lies_under_a_popup_is_marked_and_not_pressed`는 처음에 떨어지고, 혼자 다시 돌려 통과 |
| 이 PC의 창 읽기(`test_uia.py`) 25개 | 미실행 |

떨어진 까닭은 [작업 표시줄을 연 프로그램으로 착각한 것](#2026-12-28-브라우저를-처음-열-때-작업-표시줄을-창으로-착각함)이다. 처음에는 Firefox가 요소를 늦게 내주는 탓이라고 적었는데 틀렸다.

2026-12-27, PR #8 검토에서 나온 것을 고친 뒤: 1,026개를 묶음으로 나눠 돌려 모두 통과했다(기본 905, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 44, 이 PC의 창 25). ruff, mypy(61개 파일), 화면 형식 검사와 빌드도 문제없다. 957개에서 26개를 지우거나 다른 파일로 옮겼고 95개가 새로 생겼다. 이 PC의 창을 쓰는 `test_uia.py` 25개는 앱을 마지막으로 고치기 전에 돌린 것이다. 그 뒤에 고친 두 곳(폴더 이름 바꾸기의 판정, 결과에 남기는 지문)은 이 시험이 다루지 않지만, 마지막 코드로 다시 돌리지는 않았다.

2026-12-27, 위의 검사보다 먼저 리눅스에서: 다른 세션이 사용자의 PC를 쓸 수 없는 리눅스 컨테이너에서 `check.ps1`의 항목을 하나씩 돌렸다. 시험은 모두 1012개다. 957개에서 81개를 더했고, 없앤 임시 허락과 바뀐 시험 26개가 빠졌다.

| 묶음 | 결과 |
|---|---|
| 화면 형식과 빌드, ruff, mypy(Windows 기준, 61개 파일) | 문제없음 |
| 기본 891개 | 865개 통과, 26개 실패 |
| 브라우저 38개(도구, 엔진, 격리) | 모두 통과 |
| 가상 데스크톱, 공개 웹, 전체 흐름 58개 | 미실행. 가상 데스크톱 이미지를 만들 수 없었고 PowerShell이 없음 |
| 이 PC의 창 읽기(`test_uia.py`) 25개 | 미실행 |

- 리눅스에 없는 Windows 모듈(`comtypes`, `ctypes.WinDLL`, `tkinter`)은 저장소 밖에 만든 대역으로 바꿔 돌렸다. 뮤텍스도 대역이다. 그래서 Windows의 진짜 잠금은 이번에 확인하지 못했다.
- 떨어진 26개는 드라이브 문자(`C:`)가 있는 경로, 바로 가기 폴더, 열린 파일 잠금처럼 Windows의 동작이 있어야 한다. 고치기 전 코드도 같은 리눅스에서 16개가 똑같이 떨어졌다.
- 이번에 만든 시험 가운데 떨어진 것은 경로 판정과 플랫폼 확인을 리눅스에 맞춘 임시 사본에서 다시 돌려 모두 통과했다. 격리 24개, 잠금과 소유권 29개, 가짜 PC의 비교 시험 1개다. 논리는 확인했지만 Windows 검사를 대신하지는 못한다.
- 전체 흐름 시험을 조금 돌려 보니 320px 설정 화면에서 입력 칸이 넘쳤다. 고치기 전 화면에서도 같았다. 이 컨테이너에 한글 글꼴이 없는 탓으로 보인다.

2026-12-26, 제한 시간을 넘겨 온 답도 완료로 보게 고친 뒤: 957개 가운데 932개를 묶음으로 나눠 돌려 한 번에 모두 통과했다(기본 838, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 42). ruff와 mypy(60개 파일)도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다. 사용자가 PC를 쓰고 있을 수 있어 뺐다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-26, 늘린 한도로 비교 시험 12개를 다시 돌린 뒤: 953개 가운데 928개를 묶음으로 나눠 돌려 한 번에 모두 통과했다(기본 834, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 42). ruff와 mypy(60개 파일)도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다. 사용자가 PC를 쓰고 있을 수 있어 뺐다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-26, K-EXAONE의 가상 데스크톱 한도를 20번으로 늘린 뒤: 952개 가운데 927개를 묶음으로 나눠 돌려 모두 통과했다(기본 833, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 42). 기본 묶음은 처음에 하나가 떨어졌다. 시험 도우미가 만든 이름이 겹친 것이라([기록](#2026-12-26-호출-한도를-견주며-나온-것)) 고친 뒤 묶음 전체를 다시 돌렸다. ruff, mypy(60개 파일), 화면 형식 검사와 빌드도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다.

2026-12-26, 호출 한도 시험을 마친 뒤: 940개 가운데 915개를 묶음으로 나눠 돌려 한 번에 모두 통과했다(기본 821, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 42). ruff와 mypy(60개 파일)도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다. 사용자가 PC를 쓰고 있을 수 있어 뺐다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-24, 사고 수준 시험을 마친 뒤: 시험 도구와 채점기만 바뀌어 기본 묶음만 다시 돌렸다. 819개 모두 통과했다. ruff도 문제없다. 시험은 모두 938개다.

2026-12-24, 화면 읽기가 끊기던 것을 고친 뒤: 936개 가운데 911개를 묶음으로 나눠 돌려 한 번에 모두 통과했다(기본 817, 브라우저와 웹 43, 전체 흐름 9, 가상 데스크톱 42). ruff와 mypy(60개 파일)도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다. 사용자가 PC를 쓰고 있을 수 있어 뺐다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-24, Haiku 비교 시험을 마친 뒤: 934개 가운데 909개를 묶음으로 나눠 돌렸다. 화면 형식과 빌드, ruff, mypy(60개 파일)는 문제없다.

| 묶음 | 결과 |
|---|---|
| 기본 | 817개 통과 |
| 브라우저와 웹 | 43개 통과 |
| 전체 흐름 | 9개 통과 |
| 가상 데스크톱 | 40개 가운데 37개 통과. 떨어진 3개는 겹치지 않게 다시 돌려 모두 통과 |
| 이 PC의 창 읽기(`test_uia.py`) | 25개. 사용자가 PC를 쓰고 있을 수 있어 돌리지 않음 |

- 떨어진 `test_mock_run_by_text_on_the_real_sandbox`는 창이 바뀌는 순간 화면을 읽다가 끊긴 것(`UI_NO_ANSWER`)이다. 실제 비교 시험에서도 세 번 나왔다. 모의 모델은 각본대로만 움직여 이어 가지 못한다. 그 뒤에 [고쳤다](#2026-12-24-저장-창에서-화면-읽기가-끊기던-것).
- `test_fields_inside_a_label_are_listed`와 `test_what_lies_under_a_popup_is_marked_and_not_pressed`는 브라우저 창이 제때 뜨지 않은 것이다. 다른 묶음과 화면 빌드를 함께 돌리던 때였다. 따로 세 번 돌려 모두 통과했다. 부하 때문으로 보이지만 확정하지는 못했다.

2026-12-23 오후, 비교 시험 도구를 고친 뒤: 901개 가운데 876개를 돌려 한 번에 모두 통과했다(기본 785, 브라우저와 웹 43, 전체 흐름 8, 가상 데스크톱 40). ruff와 mypy(60개 파일)도 문제없다. 돌리지 않은 25개는 이 PC에 창을 띄우는 `test_uia.py`다. 사용자가 PC를 쓰고 있을 수 있어 뺐다. 화면 코드는 바뀌지 않아 다시 빌드하지 않았다.

2026-12-23 오전, PR #6 검토에서 나온 것을 고친 뒤: 885개. `check.ps1`과 같은 항목을 묶음으로 나눠 돌렸다. 화면 형식과 빌드, ruff, mypy(60개 파일)는 문제없다.

| 묶음 | 결과 |
|---|---|
| 기본 | 769개 통과 |
| 브라우저와 웹 | 43개 통과 |
| 전체 흐름 | 8개 통과 |
| 가상 데스크톱 | 40개 가운데 38개 통과. 떨어진 2개는 따로 세 번 돌려 모두 통과 |
| 이 PC의 창 읽기(`test_uia.py`) | 25개 가운데 23개 통과, 1개 실패, 1개 건너뜀 |

- 가상 데스크톱에서 떨어진 둘은 `test_menu_dialogs_and_stale_ids`(화면 도구가 제시간에 답하지 않음)와 `test_a_page_that_loads_late_can_be_waited_for`(브라우저 창이 늦게 뜸)다. Docker를 막 켠 뒤 다섯 묶음을 함께 돌린 때라 부하 때문으로 보이지만 확정하지는 못했다.
- `test_uia.py`는 사용자가 PC를 쓰는 동안 돌렸다. 떨어진 `test_a_click_through_overlay_does_not_hide_the_window`는 다른 창이 시험 창을 덮은 것이고, 건너뛴 것도 사용자가 쓰는 중이어서다. 하루 전 같은 `app/host` 코드로는 25개 모두 통과했다.

2026-12-22, 여러 모델과 비교 시험까지 넣은 뒤: 859개. 브라우저와 웹 43개, 가상 데스크톱 39개, 전체 흐름 8개, 나머지 769개로 나눠 동시에 돌렸다. `check.ps1 -Quick`도 끝까지 통과했다(화면 빌드, ruff, mypy 60개 파일, 시험 768개 통과, 1개 건너뜀). 한 번에 모두 통과한 것은 아니다.

- 전체 흐름 시험 하나는 "자동"의 이름을 "자동 (무료)"와 "자동 (연습 모드)"로 나눈 것을 시험이 따라가지 못해 떨어졌다. 시험을 고치고 8개를 다시 돌려 모두 통과했다.
- `test_uia.py`는 이 PC의 바탕화면에 시험용 창을 띄운다. 사용자가 PC를 쓰는 동안 돌려서 여덟 번 가운데 세 번은 서로 다른 시험이 하나씩 떨어지고(글 앞에 `a`가 끼어듦, 다른 창이 앞으로 나옴, 다른 창이 덮음) 두 번은 하나씩 건너뛰었다. 건너뛴 것은 제어 프로세스가 사용자가 쓰는 중이라고 판정한 때다(`check.ps1`에서 건너뛴 하나는 이름이 남지 않아 이 파일의 시험으로 짐작한다). 떨어진 셋도 같은 까닭으로 보이지만 확정하지는 못했다. 나머지 세 번은 25개 모두 통과했다. PC를 쓰지 않을 때 돌리는 편이 좋다.

2026-12-21, 이 PC 다루기까지 넣은 뒤: 700개 모두 통과. 화면 형식 검사와 빌드, ruff, mypy(60개 파일)도 문제없음. `check.ps1`과 같은 항목을 묶음으로 나눠 돌렸다(가장 긴 묶음 3분 25초). 기본 묶음에서 `test_host.py`의 단축키 시험 하나는 실제 시험을 하던 비서가 `Ctrl+Alt+F10`을 쓰고 있어 건너뛰었고, 비서를 끈 뒤 다시 돌려 통과했다.

2026-12-21, 화면 그림 방식에 승인을 넣은 뒤: 541개 모두 통과, 건너뛴 시험 없음. 화면 형식 검사와 빌드, ruff, mypy(50개 파일)도 문제없음. `check.ps1`과 같은 항목을 묶음으로 나눠 돌렸다(가장 긴 묶음 3분 40초). `test_gui.py`의 하나는 처음에 실패했다. 이제 창이 없으면 키를 받지 않는데 옛 시험이 창 없이 키를 눌렀기 때문이다. 시험의 순서를 고치고 그 하나만 다시 돌려 통과했다.

2026-12-21, K-EXAONE 가상 데스크톱까지 넣은 뒤: 465개 모두 통과, 건너뛴 시험 없음. 화면 빌드, ruff, mypy(50개 파일)도 문제없음. `check.ps1`과 같은 항목을 네 묶음으로 나눠 동시에 돌렸다(가장 긴 묶음 4분 22초).

2026-12-17, K-EXAONE 호출 간격을 고친 뒤: 317개 가운데 309개 통과. Docker Desktop을 끈 채로 돌려 가상 데스크톱 시험 6개는 건너뛰고 2개는 실패했다. Docker를 켜고 가상 데스크톱 시험 9개만 다시 돌려 모두 통과했다. 화면 빌드, ruff, mypy(48개 파일)도 문제없음.

그 뒤 연결 확인에 쓰는 자료(`providers/check.py`)를 고치고 시험 하나를 더했다. 이때는 `check.ps1 -Quick`만 다시 돌렸다: 273개 통과, 실패 0 (58.05초, 브라우저·가상 데스크톱·인터넷 시험 45개는 제외).

## 그램 실측

2026-12-16, LG 17ZD90TL-GX79K (Core Ultra 7 258V, 메모리 31.6GB), 전원 연결, 연습 모드.

| 항목 | 값 |
|---|---|
| 시작해서 쓸 수 있을 때까지 | 4.8초 |
| 쉬는 동안 | 메모리 144MiB (프로세스 4개), CPU 코어 하나의 0.86% (60초 평균) |
| 웹 작업 | 4.4초, 메모리 최대 268MiB |
| 가상 데스크톱 작업 | 10.6초, 앱 최대 224MiB + 컨테이너 약 58MiB |
| 작업이 끝난 뒤 | 메모리 147MiB, 컨테이너 0개 |
| 강제로 끈 20초 뒤 | 남은 프로세스 0개, 컨테이너 0개 |
| 디스크 | `.venv` 293MiB, `.browsers` 977MiB, `node_modules` 411MiB, 화면 8MiB, 가상 데스크톱 이미지 1.3GB |

2026-12-21, 실제 K-EXAONE으로 가상 데스크톱을 다룰 때 컨테이너는 메모리 42~100MB, 브라우저를 열면 433MB였다. CPU는 평균 1~18%(코어 하나가 100%)였다. 한 가지 일에 19초에서 9분이 걸렸고 대부분 모델과 서버를 기다린 시간이다.

위 표의 시간은 연습 모드 기준이다. 실제 모델은 생각하는 시간이 더해진다. Docker Desktop 자체의 메모리는 다른 프로젝트의 컨테이너와 섞여 따로 재지 못했다.

2026-12-19, 실제 작업에서 찾은 문제를 모두 고친 뒤: Docker Desktop을 켜고 돌려 323개 모두 통과, 건너뛴 시험 없음(5분). 화면 빌드, ruff, mypy(48개 파일)도 문제없음.

## 쓴 돈

| | 호출 | 비용 |
|---|---|---|
| Claude | 189회 (모두 Haiku 5.5, 모두 성공) | $0.064817 |
| K-EXAONE | 503회 (성공 366, 실패 137) | 무료, $0 |

위 표는 평소 쓰는 비서의 기록이다. 이 PC 다루기의 시험과 녹화는 따로 세어 378회(성공 221, 실패 157. 실패의 150번은 서버가 붐빈다는 답)이고 역시 $0이다.

2026-12-22의 모델 비교 시험도 따로 세어 K-EXAONE 424회(성공 385, 실패 39), Claude 0회, $0이다. 그 뒤 B15만 다시 돌린 것은 K-EXAONE 85회(성공 70, 거절 15)로 역시 $0이다. 2026-12-23부터 24일까지 Haiku와 견주려고 다시 돌린 것은 294회(성공 286, 실패 8)이고 $0이다.

Claude에 쓴 돈은 A02의 $0.000005와 Haiku 비교 시험의 $0.064812(188회)다. 개발 검증 예산 $5 가운데 $4.935183이 남았다. 금액을 알 수 없는 호출은 없다.

K-EXAONE은 2026-12-21까지, Claude는 2026-12-24까지의 값이다. K-EXAONE 가운데 가상 데스크톱 시나리오가 390회(성공 267, 실패 123)이고, 실패의 대부분은 서버가 붐빈다는 답이다.

프롬프트 캐시는 여러 번 이어지는 Claude 작업에 켜 두었다. Haiku 비교 시험에서 캐시가 없을 때의 어림 $0.147이 $0.065로 줄었다(56%).

## 오류와 해결

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 승인한 사이트를 같은 작업에서 또 물음 | 승인 직후의 허용 목록이 도구에 전달되지 않음 | 승인 즉시 작업 맥락에 반영 | `test_allowing_a_site_once_is_enough` |
| 백업을 되돌리면 예전 유료 허락과 로그인 표시가 되살아남 | 설정 표를 통째로 되돌림 | 허락, 동의, 로그인 표시는 지우고 다시 묻게 함 | `test_backup_then_restore` |
| 되돌리는 중 결과 파일이 열려 있으면 기록이 반만 바뀜 | 폴더를 하나씩 옮기다 멈춤 | 하나라도 실패하면 모두 원래대로 | `test_file_in_use_puts_everything_back` |
| 시작 1분 뒤 서버가 꺼짐 | `start.ps1`이 `/health`에 없는 값을 기다림 | 응답 모양(`db`, `worker`)에 맞춤 | 실제 콘솔에서 확인 |
| 끌 때 영어 오류가 쏟아짐 | 일꾼이 Ctrl+C를 그대로 받음 | 조용히 마무리하고 종료 | 실제 콘솔에서 확인 |
| 절전 뒤 작업이 시간 초과로 실패 | 멈춰 있던 시간도 제한 시간에 들어감 | 15초 넘게 건너뛴 시간은 빼고 셈 | `test_sleep_does_not_count_as_work` |
| 인터넷이 끊겨 실패했는데 이유가 안 나옴 | 점검 실패 문구만 보여 줌 | 마지막 오류를 함께 표시 | `test_failure_tells_the_real_reason` |
| 화면 그림을 직접 지울 방법이 없음 (지시서 §9) | 자동 삭제만 만들고 빠뜨림 | 설정 화면에 보관 기간과 삭제 버튼 추가 | `test_delete_screens_keeps_running_task_and_results` |
| 좁은 화면에서 글이 옆으로 넘침 | 긴 주소와 버튼 줄바꿈 | CSS 수정 | `test_every_screen_fits` |
| Windows에서 빌드한 화면 파일 이름이 나뉘어 일부 페이지가 안 열림 | Next.js 정적 빌드의 폴더 구조 | `flatten-export.mjs`로 정리 | `test_every_screen_fits` |

### 2026-12-17 실제 연결에서 나온 것

모의 서버로는 드러나지 않던 문제다. 첫 확인은 사용자가 설정 화면에서 눌렀고, 원인을 찾고 고친 뒤 다시 확인했다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 세 번째 호출에서 429로 거절됨 | K-EXAONE은 1초에 1번만 받는데 앞 호출이 0.7초 만에 끝나자 바로 이어 보냄. 한도를 기록만 하고 간격은 지키지 않았음 | 보내기 직전에 차례를 기다림(1.2초 간격). 서버와 일꾼이 차례를 DB로 나눔 | `test_check_keeps_the_pace_the_server_allows`, `test_turns_are_shared_and_survive_clock_change` |
| "도구 결과 이해"가 부족으로 나옴 | 모델은 결과를 바르게 읽었지만, 확인용 결과에 본문이 없어 답하기 전에 본문을 더 읽으려 함 | 확인용 결과를 실제 `browser_open_url`과 같은 모양으로 바꿈. 합격 기준은 그대로 | `test_check_shows_a_page_like_the_real_tool` |
| 첫 호출이 30초 뒤 500으로 실패 (한 번) | K-EXAONE 서버 쪽 오류로 보임. 1분 뒤 같은 요청은 성공 | 고칠 것 없음. 작업 중이라면 두 번까지 다시 해 본다 | `test_rate_limit_waits_then_retries` |
| 남은 호출이 늘 "1초에 1번 중 0번"으로 보임 | 방금 부른 직후의 값이라 항상 0 | 1분과 하루 한도만 보여 줌 | 없음 |

응답 시간은 짧은 답 0.7~3초, 생각이 길어지면 7~12초였다(성공한 16번 기준).

### 2026-12-17 실제 작업을 맡겨 본 결과

| 작업 | 결과 | 시간 | 모델 호출 | 실제 페이지와 대조 |
|---|---|---|---|---|
| Python·Node.js 최신 버전 → `최신버전.md` | 완료 | 43초 | 6번 | 버전과 날짜 모두 일치 |
| 같은 작업, 안내문을 고친 뒤 | 서버 500 오류로 멈춤 → '이어서 하기'로 완료 | 174초 | 5번 | 첫 작업과 같은 값 |
| 여행 분야 책 11권 → `여행책.csv`, 가장 싼 책 재고 | 완료 | 196초 | 12번 | 가격·재고 일치. CSV 한 줄의 칸이 밀림 |
| 같은 작업, CSV 검사를 넣은 뒤 | **실패** (호출 한도 12번) | 77초 | 12번 | 파일을 만들지 못함 |
| 같은 작업, 요소 목록을 고친 뒤 | **실패** (호출 한도 12번) | 52초 | 12번 | 파일은 11권 모두 일치. 마지막 답을 쓰기 전에 한도에 닿음 |
| 같은 작업, 남은 횟수 안내와 파일 이름 확인을 넣은 뒤 (12-19) | 완료 | 71초 | 9번 | 11권 모두 일치, 재고 3권 일치 |
| 한 번 더 (12-19) | 완료 | 62초 | 10번 | 11권 모두 일치, 재고 3권 일치 |

찾은 문제:

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 글 파일 하나 만드는 일에 가상 데스크톱까지 제안 | `propose_task` 설명이 헷갈리게 적혀 있었음 | 설명을 고침. 실제 모델로 다섯 번 확인해 모두 맞게 제안 | 없음 (모델 판단) |
| 자기가 만든 파일을 고치려고 덮어쓰기 승인을 물음. 답에 `/work/` 경로가 나옴 | 작업 안내문에 없던 내용 | 한 번에 저장하고 이름만 말하라고 안내문에 적음 | 없음 (모델 판단) |
| 제목에 쉼표가 있으면 CSV 칸이 밀림 | 모델이 큰따옴표로 감싸지 않음 | 줄마다 칸 수를 세어 다르면 저장하지 않고 돌려보냄. Excel용 BOM도 붙임. 실제 작업에서 한 번 걸러 냄 | `test_broken_csv_goes_back_to_the_model` |
| `파이썬버전.md`를 `python버전.md`로 바꿔 제안 | 모델이 이름을 옮겨 적음 | 사용자가 말한 파일 이름이 제안에 없으면 돌려보냄 | `test_proposal_keeps_the_file_name_the_user_said` |
| 책 상세 페이지를 모두 열다가 호출 한도를 다 씀 | 요소 목록이 줄인 제목을 그대로 주고, 같은 링크를 두 번 세고, 60개에서 말없이 끊음 | 전체 제목을 주고, 중복을 빼고, `next_offset`으로 이어 보게 함. 실제 작업에서 상세 페이지를 1곳만 엶 | `test_list_page_gives_full_names_and_the_rest`, `test_picture_link_is_judged_by_its_description` |
| 다 해 놓고 답을 못 쓴 채 실패 | 모델이 파일을 `travelbook.csv`로 저장했다가 `여행책.csv`로 다시 저장하며 호출을 더 씀. 남은 횟수를 모델에게 알리지 않음 | 2번 남았을 때와 마지막 차례에 알림. 목표에 적힌 글 파일 이름과 다르면 저장하지 않고 돌려보냄. 한도 12번은 지시서 기본값이라 그대로 둠 | `test_model_call_limit`, `test_file_name_the_goal_did_not_ask_for_is_sent_back` |

K-EXAONE 서버의 500 오류는 8번 있었고, 실패한 호출은 대부분 30초쯤 기다린 뒤에 끝났다. 원인은 모른다. 앱은 정한 대로 두 번 다시 해 보고 멈췄다.

12-19에는 호출 한도 거절(429)이 5번 나왔다. 우리 간격 탓으로 보이지 않는다. 이틀 만에 보낸 첫 호출도 거절됐고, 앞 호출이 끝나고 0.04초 뒤에 보낸 호출은 통과했다. 서버가 기다릴 시간을 알려 주지 않아 앱이 10초를 기다렸고, 두 작업 모두 그 뒤 이어서 끝났다. 원인을 모르므로 기다리는 시간은 바꾸지 않았다.

### 2026-12-17 독립 검토에서 찾은 것

다른 검토자가 코드만 읽고 의심한 곳과, 브라우저 코드를 다시 읽으며 의심한 곳을 모두 실제로 재현해 본 뒤 고쳤다. 아래는 재현된 것만 적었다.

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 로그인한 주소와 다른 하위 주소(`nid.naver.com`과 `mail.naver.com`)의 내용이 K-EXAONE으로 나감 | 로그인이 이어지는 사이트 전체를 같은 곳으로 봄 | `test_whole_site_counts_as_signed_in` |
| 로그인한 사이트를 읽고 쓴 답이 대화에 남아 K-EXAONE으로 나감 | 그 대화에 표시를 남겨 K-EXAONE에 맡기지 않음. 로그인을 지워도 표시는 남음 | `test_answer_from_signed_in_site_stays_away_from_exaone` |
| `010 - 1234 - 5678`, `(010) 1234-5678`, 긴 줄표, `hong(at)example.com` 같은 표기를 가리지 못함 | 구분 기호를 넓힘 | `test_personal_data_never_leaves` |
| JSON 글 속 비밀번호(`{"password": …}`)를 가리지 못하고, 줄바꿈 뒤 이메일을 되돌릴 때 글자가 하나 더 붙음 | 도구 결과의 JSON을 풀어서 값마다 가림 | `test_secret_in_json_text_is_removed`, `test_line_breaks_in_page_text_survive_masking` |
| 지출 기록이 어긋나 막힌 상태에서 미정산 하나를 닫으면 막힘이 풀림 | 그 건의 차액만 최고 기록에 반영 | `test_reconcile_does_not_hide_missing_spending` |
| 다른 프로그램이 최고 기록 파일을 여는 순간 정산이 실패해 작업이 죽음 | 잠깐씩 다시 시도하고, 그래도 안 되면 다음 정산 때 따라잡음 | `test_busy_highwater_file_does_not_lose_a_paid_answer` |
| 보내지지 않은 양식(빈 필수 칸, 확인 창)을 "보냄"으로 기록 | 실제로 나간 요청과 사이트의 응답을 보고 판단 | `test_unsent_form_is_not_reported_as_sent`, `test_rejected_form_is_not_success` |
| 승인 한 번으로 페이지가 같은 주소에 여러 번 보낼 수 있음 | 요청 하나가 지나가면 닫음 | `test_one_approval_sends_once` |
| 승인 카드에 이름이 같은 칸은 하나만, 긴 글은 500자까지만 보임. 칸 이름이 `action`이면 양식을 잘못 읽음 | 실제로 보내는 값을 모두 읽음 | `test_approval_shows_everything_that_is_sent` |
| `?mode=delete` 같은 주소나 그림뿐인 로그아웃 링크, 그런 주소를 바로 여는 일에 승인을 묻지 않음 | 주소 전체와 이름표를 보고, 주소를 열 때도 같은 기준으로 물음 | `test_addresses_that_change_things_need_approval` |
| 읽는 중에 페이지가 허용하지 않은 사이트로 넘어가면 그 글을 읽음 | 읽을 때마다 지금 주소를 다시 확인 | `test_late_redirect_to_unapproved_site_is_not_read` |
| 새 창 링크를 누르면 실패로 나오고, 창이 닫히면 브라우저를 하나 더 켬 | 지금 창에서 열고, 창이 닫히면 남은 창으로 돌아감 | `test_new_windows` |
| IP 숫자로 된 주소를 허용 사이트로 받음 | 거절 코드가 바로 위의 예외 무시 구문에 묻혀 있던 것을 고침 | `test_bad_domains` |
| 모델이 답하는 순간 누른 취소가 승인 요청에 묻힘 | 상태를 바꿀 때 취소를 먼저 확인 | `test_cancel_pressed_as_a_step_ends_is_kept` |
| 승인 카드가 뜨자마자 승인하면 작업이 계속 기다림 | 기다림으로 바꿀 때 남은 승인 요청이 있는지 확인 | `test_approval_faster_than_status_is_not_lost` |
| 멈춰 둔 사이 지우거나 고친 기억이 이어서 할 때 모델에게 다시 감 | 이어서 하기 전에 앞서 보낸 글에서도 바꿈 | `test_paused_task_forgets_changed_memory` |
| 백업을 되돌리면 승인을 기다리던 작업이 이어지지 않고, 막 승인한 것은 되살아남 | 모두 만료시키고 "이어서 하기"로 멈춰 둠 | `test_restored_approvals_are_asked_again` |
| 깨진 글자나 실행 전 판정 오류가 작업 전체를 실패시킴 | 깨진 글자는 물음표로 바꾸고, 오류는 모델에게 돌려줌 | `test_broken_characters_do_not_kill_the_task`, `test_cut_emoji_can_be_stored`, `test_tool_preparation_error_is_reported_to_model` |
| 페이지가 판정 뒤 누르기 직전에 검색 양식을 보내기 양식으로 바꾸면 승인 없이 전송됨 | 누르기 직전에 다시 판정해 달라졌으면 누르지 않음 | `test_form_changed_after_judgement_is_not_clicked` |
| 접수 뒤 다른 사이트로 넘어가면 모델이 보낸 줄 모르고 다시 보내려 함 | 이미 보냈다고 결과에 적음 | `test_model_is_told_that_form_was_sent` |
| 멈춘 페이지 하나가 다른 작업과 대화까지 세움 | 도구 하나를 180초로 제한하고 브라우저를 새로 켬 | `test_frozen_tool_does_not_freeze_the_assistant` |
| 가상 데스크톱의 파일을 꺼내는 순간 취소하면 작업이 계속됨 | 일하는 중에는 취소 표시를 지우지 않고 다음 확인 때 멈춤 | `test_cancel_while_collecting_files_really_stops` |
| 프로그램을 다시 켠 뒤 바로 끝내면 가상 데스크톱에 저장한 파일을 잃음 | 켜져 있던 데스크톱을 이어받아 꺼냄 | `test_desktop_files_survive_restart` |
| 동작을 마치고 기록하는 사이에 꺼지면 같은 동작을 되풀이함 | 끝난 기록이 있으면 다시 하지 않음 | `test_finished_action_is_not_repeated_after_crash` |
| 계좌번호를 가릴 때 다음 줄의 날짜까지 지움 | 같은 줄에서만 찾음 | `test_next_line_after_account_number_survives` |
| 브라우저가 켜지지 않을 때마다 보조 프로세스가 남음 | 실패하면 바로 정리 | `test_failed_browser_start_leaves_nothing_running` |
| 시험이 끝나고 정리할 때 번호만 같은 남의 프로세스(`csrss.exe` 등)를 끄려고 함. 이번에는 권한이 없어 실패했고 그 프로세스들이 살아 있는 것을 확인함. 앞선 실행까지는 확인할 수 없음 | 부모보다 먼저 생긴 프로세스는 자식으로 보지 않음 | 시험 도우미 `processes`. 그 번호로 다시 불러 빈 목록이 나오는 것을 확인 |

### 2026-12-20~21 K-EXAONE으로 가상 데스크톱을 다루며 나온 것

실제 모델에게 맡긴 결과는 [EXAONE_COMPUTER_USE.md](EXAONE_COMPUTER_USE.md)에 있다. 아래는 독립 검토와 실제 작업에서 찾아 모두 실제 컨테이너에서 재현한 것이다.

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 열린 메뉴에 가린 파일을 누르면 그 위의 메뉴 항목이 눌림. 실제 작업에서 Close Window가 눌렸고, Save나 Remove였으면 승인 없이 실행됨 | 메뉴를 닫고 그 창을 앞으로 가져온 뒤 누름. 그래도 가려져 있으면 누르지 않음 | `test_click_lands_on_the_judged_element_not_on_what_covers_it` |
| 열린 메뉴에서 `s`, 질문 창에서 `alt+r`로 승인 없이 덮어씀. 메뉴 키로 명령 창을 엶 | 막을 키가 아니라 쓸 키를 적은 목록으로 바꿈 | `test_key_policy`, `test_keyboard_cannot_go_around_approval` |
| 파일 45개를 지우는데 승인 창에 13개만 보임 | 화면 밖에서 골라진 줄까지 셈 | `test_file_manager_keys_reach_neither_commands_nor_hidden_files` |
| 격리된 브라우저로 컨테이너의 `/etc/hosts`를 읽음 | 브라우저 정책으로 `/work`만 허용 | `test_browser_opens_only_files_in_the_work_folder` |
| 토큰 칸의 값이 판정용 응답에 섞여 나옴 | 컨테이너 안에서 값을 뺌 | `test_secret_fields_never_leave_the_container` |
| 도구 요청 번호에 숫자가 우연히 이어지면 주민등록번호로 보고 작업을 멈춤 | 번호를 글자로만 만듦 | `test_tool_history_round_trip` |
| 목록의 줄에 `select`를 할 수 있다고 적어 놓고 부탁하면 거절함 | 적은 대로 되게 함 | `test_click_lands_on_the_judged_element_not_on_what_covers_it` |
| 하지 않은 일을 완료로, 한 일을 실패로 판정함(빈칸 든 파일 이름, 예전 파일, 저장 안 한 창) | 실제 창과 이번에 바뀐 파일로 판정 | `test_completion_is_judged_by_screen_and_files`, `test_what_was_not_done_is_not_complete` |
| 지운 파일을 "저장됨"이라고 알림 | 실제로 저장된 것만 적음 | `test_what_was_not_done_is_not_complete` |
| 계산기 단추를 하나씩 누르다 행동 25번을 다 씀 | 식을 통째로 쓰라고 알리고, 10번 이하로 남으면 남은 횟수를 알림 | `test_remaining_actions_are_told` |
| 사용자가 직접 조작한 뒤 예전 요소 번호로 엉뚱한 곳을 누를 수 있음 | 번호를 모두 버리고 화면부터 다시 읽게 함 | `test_user_control_makes_old_numbers_useless` |
| 자동 시험의 정리 작업이 쓰고 있던 비서의 가상 데스크톱을 지움. 시나리오 하나(7d)를 망침 | 컨테이너에 데이터 폴더 표시를 붙이고 자기 것만 치움 | `test_cleanup_spares_the_desktop_of_another_assistant` |
| 홈 화면을 빌드한 때와 다른 시간대에 열면 React 오류가 남(첫 버전부터) | 상태를 받기 전에는 시각과 무관한 인사말을 씀 | `test_ui.py`의 화면 오류 검사 |

K-EXAONE의 429는 우리 호출 한도가 아니라 서버가 붐벼서(`service is busy`) 나는 것이었다. 응답 헤더에는 한도가 늘 남아 있었다. 이제 두 경우를 구별하고, 붐빌 때는 10초씩 늘려 가며 다섯 번까지 다시 해 본다.

### 2026-12-21 시연 영상을 만들며 나온 것

| 문제 | 해결 | 확인 |
|---|---|---|
| 가상 데스크톱의 배경색이 검정으로 나옴. 색을 칠하는 프로그램이 끝나는 순간 `Xvfb`가 화면을 초기화함 | `sandbox/start.sh`의 `Xvfb`에 `-noreset`을 더하고 이미지를 다시 만듦 | 녹화한 화면. 자동 시험은 없음 |
| Claude용 가상 데스크톱 도구로는 계산기를 열 수 없음(`desktop_open_app`의 선택지가 세 가지뿐) | 선택지에 계산기를 더함 | `test_picture_mode_is_judged_by_what_really_happened` |
| 화면 그림 방식의 완료 점검은 저장된 파일이 없으면 무조건 실패로 봄. 계산이나 파일 확인은 답이 맞아도 실패가 되고, 저장하지 않은 창은 보지 않음 | 모델이 화면을 본 순간의 실제 창과 계산기 값을 근거로 남기고, 글 방식과 같은 규칙으로 판정함. 화면 한 장마다 약 0.5초가 더 걸림 | `test_picture_mode_is_judged_by_what_really_happened`, `test_picture_mode_without_looking_is_not_complete` |
| 화면 그림 방식에는 예전 결과 파일(`이전결과`)을 넣어 주지 않음. 넣으면 승인 없이 덮어쓸 수 있음. 좌표만 받아서 무엇을 누르는지 모르기 때문 | 사용자가 "승인 받기"로 정함. 아래 "화면 그림 방식의 승인"에서 고침 | 아래 표 |
| "비밀번호"라는 낱말이 든 평범한 문장도 입력을 막음 | 안전한 쪽으로 틀리는 것이라 그대로 둠. 모델이 글을 바꿔 다시 씀 | 시연 A 두 번 |

### 2026-12-21 화면 그림 방식의 승인

사용자 결정에 따라 그림 방식(Claude, 연습 모드)에도 예전 파일을 넣고, 덮어쓰기와 삭제는 글 방식처럼 승인을 받게 했다. 설계는 [ADR 0006](adr/0006-vision-approval.md)에 있다. Claude는 부르지 않았다.

| 문제 | 해결 | 확인 |
|---|---|---|
| 저장한 파일을 고치고 `ctrl+s`를 누르면 묻지 않고 덮어씀 | 누르기 직전에 앱이 그 자리를 읽고 글 방식의 규칙으로 판정함 | `test_editing_an_earlier_file_waits_for_the_user`(허락, 거절) |
| 덮어쓰기 확인 창의 이름이 비어 있어 뒤의 저장 창으로 판정하고 그대로 덮어씀 | 창 순서와 위치로 맨 위 창을 찾음 | 같은 시험, `test_the_window_on_top_decides` |
| 작업 표시줄이 빈 바탕으로 읽혀 눌림. 그 설정 창에 적은 명령이 실행되고 파일도 덮어씀(따로 맡긴 검토에서 나옴) | 읽을 수 없는 자리는 누르기와 휠을 막음. 작업 표시줄의 실행 단추와 설정 프로그램도 이미지에서 뺌 | `test_taskbar_cannot_start_programs`, `test_nothing_happens_outside_windows` |
| 저장·열기 창의 오른쪽 메뉴로 파일을 묻지 않고 아주 지움(검토에서 나옴) | 그 창의 오른쪽 클릭을 막고, 지우기 단추는 어느 창에서나 승인을 받음 | `test_file_dialog_cannot_delete` |
| 판정하고 누르는 사이에 화면이 바뀌면 다른 것이 눌림 | 입력 직전에 한 번 더 읽어 달라졌으면 누르지 않음 | `test_input_is_dropped_when_the_screen_changed_after_the_check` |

- 편집기, 파일 관리자, 브라우저, 계산기의 단추와 메뉴 81곳에서 앱이 읽은 이름이 실제와 모두 같았다.
- 파일을 다른 폴더로 빠르게 끌어 놓으면 아무 일도 일어나지 않는다. 파일은 그대로다. 복사해서 붙여 넣는 것은 되고 덮어쓸 때 승인을 받는다(`test_pasting_over_a_file_asks`).
- 누르거나 입력할 때마다 약 0.7~0.8초가 더 걸린다.
- 이미지 이름이 `personal-agent-sandbox:3`으로 바뀌었다. 다른 PC에서는 `scripts\setup.ps1`을 다시 실행해야 한다.

### 2026-12-21 이 PC의 프로그램을 다루며 나온 것

사용자가 허락한 뒤 실제 마우스와 키보드로 돌려 보며 찾았다. 설계는 [ADR 0007](adr/0007-windows-native.md), 시험 결과는 [WINDOWS_COMPUTER_USE.md](WINDOWS_COMPUTER_USE.md)에 있다.

| 문제 | 해결 | 확인 |
|---|---|---|
| 실제 계산기의 단추를 하나도 누르지 못함. LG 그램의 `LGDisplayService`가 화면 전체에 덮어 둔 투명 창을 "가린 창"으로 봄 | 클릭을 받을 창은 Windows에 묻고, 겹친 요소는 그 창의 목록으로 따짐 | `test_a_click_through_overlay_does_not_hide_the_window`, 실제 계산기 단추 36개 |
| 한 차례에 여섯 번 넘게 누르면 모델이 보던 화면이 밀려나 다음 누르기를 거절함 | 화면마다가 아니라 모델의 차례마다 하나씩 기억함 | `test_many_presses_in_one_turn_keep_the_screen_the_model_saw` |
| 모델이 3480을 누르려다 요소 번호 3, 4, 8을 골라 계산기를 최대화하고 닫음 | 글자로 매겨 봤지만 한두 칸씩 밀려 1280을 누름. 이름이 짧고 하나뿐인 단추는 이름을 그대로 번호로 씀(`s3-곱`, `s3-7`) | `test_buttons_are_called_by_their_names`, `test_names_that_cannot_be_numbers` |
| 계산기에 `*` 키를 보내면 모르는 키라고 거절함 | 기호를 숫자판 키로 바꿈 | `test_calculator_symbols_are_keys_here` |
| 서버가 붐벼 거절할 때마다 10초부터 50초까지 쉬어, 기다린 시간의 88%가 쉬는 시간이었음 | 3초마다 최대 40번 다시 부름. 거절은 0.1초 만에 오고 오래 쉬어도 덜 거절당하지 않음 | `test_busy_server_is_retried_often_but_not_forever` |
| 탐색기의 새로 만들기 메뉴가 비어 보이고, 시험 폴더 밖이라며 막히고, 앞으로 가져오면 닫히고, 닫은 뒤에는 남의 창으로 보여 멈춤 | 메뉴를 주인 창에 딸린 것으로 다룸 | `test_menu_items_under_an_empty_shell_are_shown`, `test_a_menu_belongs_to_the_window_that_opened_it`, `test_a_menu_is_not_pulled_to_the_front` |
| 새 폴더의 이름 칸을 목록의 줄이 덮은 것으로 봄 | 클릭을 받을 가장 안쪽 창까지 확인함 | `test_a_click_through_overlay_does_not_hide_the_window` |
| Chrome이 띄우는 주소 추천 목록을 웹페이지로 보고 주소 칸의 Return을 막음 | Chrome이 자기 화면에 쓰는 문서는 뺌 | `test_parts_of_the_browser_itself_are_not_pages` |
| 상태 표시창이 뜰 때 사용자가 쓰던 창의 초점을 가져감 | 만든 직후 쓰던 창으로 돌려놓음 | `test_the_status_window_does_not_take_the_focus` |
| 홈페이지를 열라고 하자 모델이 `lgairesearch.com`이라는 주소를 짐작해 열려 함. 거절하자 같은 요청을 되풀이함 | 주소를 짐작하지 말고 검색 결과에서 고르라고 안내문에 적음 | W07에서 검색을 거쳐 `www.lgresearch.ai`를 엶 |
| Google이 시험용 Chrome을 자동 조작으로 보고 "로봇이 아닙니다" 확인을 띄움 | 확인을 풀거나 피하지 않고 Google을 쓰지 않음. 네이버 검색으로 바꿈 | W07 |
| 모델이 계산기의 0을 `s1-0`으로 불렀으나 Windows가 붙인 이름은 "공"이라 없는 번호라고 거절함 | 0도 다른 숫자처럼 부르게 함 | `test_zero_is_called_like_the_other_digits` |
| 계산기 단추를 한 차례에 하나씩만 요청해 호출 한도 12번을 다 씀. 녹화 때 세 번 가운데 두 번 | 안내문에 한꺼번에 요청하는 예를 넣음 | 그 뒤 두 번 돌려 단추 17개와 28개를 한 차례에 요청함 |
| 승인받은 `ctrl+s`가 "키 누르기: CAVLET_소개.txt"로 적힘 | 키는 키 이름으로 적음 | `test_an_approved_key_is_still_called_by_its_key` |
| 브라우저를 여는 순간 사용자가 끼어들면 그 창이 기록에 남지 않아 시험 도구가 닫지 못하고, 다음 시험이 시작하지 못함 | 시험 도구가 시험용 프로필로 뜬 Chrome도 닫음 | W07 다시 돌림 |
| 시험 도구에 없는 번호를 넣으면 일을 다 시킨 뒤에야 오류로 멈춤 | 시작하기 전에 쓸 수 있는 번호를 알려 줌 | `run.py W11`로 확인 |
| 녹화한 탐색기의 폴더 목록을 가리는 처리가 듣지 않아 개인 폴더 이름이 보임. LG의 투명 창을 겹친 창으로 봄 | 투명 창을 빼고, 가려졌는지 그림으로 검사해 하나라도 비치면 영상을 만들지 않게 함 | `demo/windows/cut.py`의 `check` |
| 완성한 영상에서 저장 창이 닫히는 0.25초 동안 개인 폴더 목록이 비침. README에 넣을 GIF를 보다가 찾음. 영상은 이 PC에만 있었고 올린 적이 없음 | 창은 사라졌다고 기록된 뒤에도 화면에 0.4초쯤 남는다. 가림막을 0.6초 늦게 걷고, 검사가 모든 프레임에서 "걷은 뒤 같은 그림이 보이는지, 아직 지워지는 중인지"까지 보게 함. 영상 두 편을 다시 만듦 | `check`가 고치기 전 영상을 62.63초에서 막는 것을 확인함 |
| 시험 도구가 끝날 때 새로 생긴 탐색기와 Windows 앱 창을 모두 닫음. 그사이 사용자가 연 창도 닫힐 수 있었음 | 비서가 연 창의 번호를 기록에 남기고 그 창만 닫음 | 실제 시험 |

### 2026-12-22 여러 모델을 붙이고 비교 시험을 만들며 나온 것

설계는 [ADR 0008](adr/0008-여러-모델.md)과 [0009](adr/0009-붐비는-서버와-호출-한도.md), 결과는 [MODEL_BENCHMARK.md](MODEL_BENCHMARK.md)에 있다.

| 문제 | 해결 | 확인 |
|---|---|---|
| "저장하지 마"라고 시켰는데 모델이 답한 뒤 다시 돌아가 파일을 저장함. 완료 점검이 "작성해줘"라는 낱말만 보고 저장된 파일을 요구함. 실제 시험(B03)에서 나옴 | 저장하지 말라고 했으면 저장·파일로·문서로 같은 말이 따로 있을 때만 파일을 요구함 | `test_nobody_is_sent_back_to_save_what_should_not_be_saved` |
| 저장·열기 창이 Return으로 닫히는 순간 화면을 읽으면, 된 일을 실패했다고 모델에게 알림. 모델이 같은 저장을 되풀이함. 모의 시험에서 나옴 | 화면이 자리 잡을 때까지 0.1초 간격으로 다섯 번까지 다시 읽음 | `test_closing_a_dialog_is_not_reported_as_a_failure` |
| 웹 양식에서 이름표 안에 든 확인란과 입력 칸이 목록에서 빠져 K-EXAONE이 누를 수 없음. 모의 시험에서 나옴 | 이름표 안도 훑음 | `test_fields_inside_a_label_are_listed` |
| 유료 사용을 한 번 허락하면 K-EXAONE이 막힐 때마다 묻지 않고 Claude로 넘어감 | 자동은 무료만 쓰고, 막히면 멈춤 | `test_trouble_never_moves_the_task_to_a_paid_model`, `test_loop_on_exaone_stops_without_claude` |
| Claude로 가는 글에서 연락처와 이름을 가리지 않음 | K-EXAONE과 같은 이름표를 씀. 화면 그림은 개인정보 줄을 검게 칠함 | `test_claude_path_is_masked_too`, `test_private_lines_are_painted_over_before_leaving` |
| 채점기가 "저장하지 마"를 어기고 저장한 것을 통과로 침 | 파일이 없어야 통과로 고치고, 이미 적은 기록도 실패로 고쳐 적음 | `test_saving_against_the_order_is_a_failure` |
| 그림 가리기 시험이 편집기의 깜박이는 커서 때문에 가끔 실패함 | 시험이 커서 자리를 빼고 줄의 글자만 견줌 | 같은 시험 3번 통과 |
| 웹 양식의 확인란이 "할 수 있는 동작 없음"으로 보여 K-EXAONE이 누를 수 없다고 보고 포기함. Firefox가 붙인 동작 이름(`check`)을 앱이 모름. 실제 시험(B15)에서 나옴 | 아는 이름이 없으면 프로그램이 알려 준 이름을 그대로 보여 줌 | `test_fields_inside_a_label_are_listed` |
| 긴 글이 160자에서 잘려 보이는데 모델이 전체로 여기고 "끝까지 읽었다"고 답함. 잘렸다는 표시가 `more: true`뿐이었음. 실제 시험(B13)에서 나옴 | 앞부분만 보인다는 말과 나머지를 읽는 도구 이름을 함께 적음 | `test_write_save_edit_and_overwrite_a_korean_document` |
| 3~5초 뒤에 뜨는 화면을 기다리지 못하고 새로고침만 하다 포기함. 그림 방식에는 기다리는 도구(`wait`)가 있는데 글 방식에는 없었음. 실제 시험(B15)에서 두 번 나옴 | 화면 다시 읽기에 기다릴 시간을 적을 수 있게 함 | `test_a_page_that_loads_late_can_be_waited_for` |
| 답에 굵게 적은 주소(`**https://…**`)를 별표까지 주소로 읽어, 열어 본 페이지를 열어 보지 않았다고 되돌려 보냄. 실제 시험(B07)에서 나옴 | 주소 끝의 별표를 뺌 | `test_bold_marks_are_not_part_of_an_address` |
| 비교 시험의 채점기가 번호 항목 아래에 적은 주소와 설명 줄을 항목으로 세어, 맞게 한 B16을 두 번 실패로 매김 | 번호가 있으면 번호 붙은 줄만 항목으로 셈. 1·2회차를 다시 매기고 메모에 남김 | `test_benchmark.py` |
| 비교 보고서가 그림을 못 보는 모델의 그림 시험을 "아직 돌리지 않음"으로 적음 | 할 수 없는 조합으로 적음 | `test_a_test_the_model_cannot_do_is_not_called_not_run` |

다른 검토자(별도 에이전트)가 코드를 읽고 찾은 것이다. 하나씩 실패하는 시험으로 재현한 뒤 고쳤다. 첫 두 줄은 아래의 PR #6 검토에서 규칙을 더 단순하게 바꾸면서 해결 방법과 시험이 달라졌다.

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 무료로 시작한 일이 쉬는 사이 K-EXAONE을 끄면 "자동"의 뜻이 Claude로 바뀌어 유료로 이어짐 | 무료로 시작한 일은 멈추고 모델을 고르게 함 | `test_a_free_task_never_turns_paid_when_the_free_model_goes_away` |
| Claude만 허락한 사람에게도 화면이 "자동 (무료)"라고 적음 | 자동이 지금 무엇을 뜻하는지 API가 알려 주고 화면이 그대로 적음 | `test_the_screen_is_told_which_model_auto_means` |
| 금액을 알 수 없는 답을 받고도 그 답으로 다음 행동을 함 | 그 답을 쓰지 않고 멈춤 | `test_an_answer_without_a_known_price_is_not_used` |
| DB를 새로 만들면 용도별 상한의 사용액이 0에서 다시 시작함 | DB 밖의 최고 기록에 용도별 금액을 더해 가며 적음 | `test_a_new_database_does_not_refill_a_bucket` |
| "김철수에게"처럼 조사가 두 글자면 이름을 가리지 못하고, 한 번 가린 이름이 다음 말에서 그대로 나감 | 조사를 넓히고, 한 번 가린 이름은 뒤에서도 가림 | `test_names_are_hidden_with_any_particle`, `test_a_hidden_name_stays_hidden_in_later_turns` |
| 웹 화면 그림을 보내기 전 검사가 본문 글만 봄. 입력칸에 적힌 전화번호와 안쪽 틀의 글을 놓침 | 입력칸의 값과 모든 틀의 글도 봄. 읽지 못하면 보내지 않음 | `test_picture_of_a_page_with_personal_data_is_not_sent` |
| 토큰을 미리 셀 때 받은 400을 다른 오류로 적음 | 본 호출과 같은 오류로 적음 | `test_counting_tokens_reports_a_rejected_history_the_same_way` |
| 멈춘 작업의 화면을 사용자가 직접 볼 때도 모델용 가리기를 거쳐, 가리지 못하면 볼 수 없음 | 사용자가 보는 그림은 가리기를 거치지 않음. 모델에게는 가지 않음 | `test_the_user_sees_the_screen_even_when_it_cannot_be_masked` |
| 채점기가 "1. …입니다."를 두 문장으로, 주소만 적은 줄을 항목으로, 들여 쓴 설명을 따로 짚은 것으로 셈. 맞게 한 B16을 실패로 적음 | 고치고 지난 답을 모두 다시 매김 | `test_numbered_sentences_are_counted_once`, `test_addresses_and_side_notes_are_not_list_items`, `test_reasons_under_a_finding_belong_to_it` |
| 비교 시험 도구가 금액이 정해지지 않은 호출을 $0으로 세고, 도중에 멈추면 "이 PC 다루기"를 켠 채로 둠 | 묶인 금액을 쓴 돈으로 셈. 어떻게 끝나든 원래 설정으로 되돌림 | `test_money_that_may_have_been_spent_counts`, `test_this_pc_switch_is_put_back_even_when_the_run_breaks` |

### 2026-12-22 PR #6 검토에서 나온 것

비상 정지와 "자동"의 규칙은 [ADR 0010](adr/0010-자동은-언제나-무료.md)에 있다. 모두 실패하는 시험을 먼저 쓴 뒤 고쳤다.

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 비상 정지를 DB에 적는 순간 DB가 잠겨 있으면 정지가 사라지고, 6초 뒤 다시 움직일 수 있음 | 적을 때까지 0.3초마다 다시 적고, 그 전에는 움직이지 않음 | `test_a_stop_that_could_not_be_saved_still_holds` |
| 알림이 끊기고 요청의 답으로만 정지를 알게 되면 그 작업만 멈춤 | 앱 전체를 멈춤 | `test_a_stop_heard_only_in_an_answer_stops_the_whole_app` |
| 쉬던 작업과 앱이 꺼지며 밀려난 작업이 정지를 풀자마자 이어짐 | 정지 중에 "이어서 하기"를 기다리는 상태로 옮김 | `test_a_started_task_does_not_go_on_by_itself_after_the_stop_is_released` |
| 정지한 채로 백업을 되돌리면 정지가 풀림 | 지금의 정지를 백업 DB에도 적음 | `test_restoring_does_not_release_the_emergency_stop` |
| 비교 시험과 시연 도구가 시험마다 정지를 풀고 "이 PC 다루기"를 켬. 사람이 누른 정지도 풀림 | 도구는 풀지 않음. 사람이 `--release-stop`을 붙일 때만 | `test_nobody_but_the_user_releases_the_emergency_stop`, `test_a_stop_left_on_is_released_only_when_a_person_says_so` |
| K-EXAONE을 쓸 수 없고 Claude만 허락됐으면 "자동"이 유료가 됨. 문서마다 설명도 다름 | "자동"은 무료만. 예외를 없앰 | `test_auto_is_never_paid_even_when_only_claude_is_connected`, `test_only_possible_combinations_can_be_chosen` |
| 첫 연결 시험(A02)의 답이 틀렸거나 응답이 끊기면, 돈이 나갔을 수 있는데도 Console과 맞춰 보지 않고 다시 유료로 부를 수 있었음 | 나간 돈을 맞춰 보기 전에는 거절함 | `test_a_paid_check_is_not_repeated_even_when_the_answer_is_wrong`, `test_a_check_with_an_unknown_bill_is_not_repeated` |
| 비교 시험을 끊으면 맡긴 작업이 보는 사람 없이 계속됨. 유료면 돈도 나감 | 취소하고 무효로 적은 뒤 끝냄. 도구가 갑자기 꺼져 남은 것은 다음에 시작할 때 취소함 | `test_a_broken_run_stops_the_task_and_is_done_again`, `test_only_what_a_dead_run_left_open_is_cancelled` |
| 이어서 돌릴 때 보지 못한 사이 끝난 작업을 성적에 넣음. 방해가 없었거나 시간이 엉터리일 수 있음 | 무효로 하고 새로 맡김 | `test_a_task_nobody_watched_is_not_graded` |
| 하루 한도로 멈춘 밤이 모델의 작업 시간에 들어감 | 멈춰 있던 시간을 뺌 | `test_a_night_spent_on_a_budget_pause_is_not_waiting_time` |
| 작업 하나의 한도를 다 쓰면 다음 날도 같은 데서 멈춰 시험이 끝나지 않음 | 그 돈으로 끝내지 못한 실패로 적음 | `test_running_out_of_the_task_budget_is_a_failure_not_a_pause` |
| 이 PC의 B04·B05를 끊긴 뒤 이어 할 수 없음 | 앞 시험을 준비로 다시 하고 성적에서 뺌 | `test_linked_tests_on_this_pc_are_picked_up_from_the_first` |
| 유료 비교 시험이 시작하자마자 오류로 멈출 상태였음. 도구가 예산 응답에서 없는 이름(`blocked`)을 읽음. 시험의 가짜 비서도 같은 이름을 써서 잡지 못함 | 맞는 이름(`block`)으로 고치고, 실제 장부의 응답으로 시험함 | `test_paid_runs_go_on_after_the_first_test` |
| 용도별 상한에 한 작업의 한도($0.50)만큼 남아야 시작해서, 상한이 $0.50인 Haiku는 시험 하나 뒤에 멈출 상태였음 | 상한의 10분의 1이 남으면 시작함. 상한은 전처럼 장부가 호출마다 지킴 | 같은 시험 |
| 비교 시험에서 크레딧 부족, 키 오류, 서버 오류로 끊긴 것도 모델의 실패로 적고 다시 하지 않았음 | 무효로 적고 멈춤. 같은 명령을 다시 치면 그 시험부터 함 | `test_an_outage_is_not_the_models_failure`, `test_an_outage_ends_the_run`, [예행연습](MODEL_BENCHMARK.md#돈을-쓰기-전에-한-예행연습) |
| 글로 읽는 방식이 덮인 단추를 누를 수 있어, 떠 있는 공지를 닫지 않고 신청함(B15) | 웹 화면에서 그 자리 맨 위에 무엇이 있는지 물어 `covered_by`로 적고 누르지 않음 | `test_what_lies_under_a_popup_is_marked_and_not_pressed` |
| 위를 고친 뒤 다시 한 실제 B15에서 모델이 "공지"를 찾아봤지만 0개가 나와 포기함. 덮은 것의 이름만 알려 주고 어느 단추가 거기 든 것인지는 적지 않았음 | 덮은 것 안의 요소에 `inside`를 적고, 그 이름으로 찾아지게 함 | 같은 시험 |

- 가상 데스크톱 이미지가 `personal-agent-sandbox:6`으로 바뀌었다. 다른 PC에서는 `scripts\setup.ps1`을 다시 실행해야 한다.
- DB에 칸이 늘었다(0004). 다음에 비서를 켤 때 저절로 바뀐다.

### 2026-12-23~24 Haiku 비교 시험을 하며 나온 것

임시 허락의 규칙은 [ADR 0011](adr/0011-haiku-임시-허락.md)에 있다. 이 기능은 2026-12-27에 [없앴다](#2026-12-27-pr-8-검토에서-나온-것). 아래 표의 `trial` 시험들도 함께 없어졌다. 사용자의 글 파일, `Ctrl+Alt+F10`, 두 번 누른 허락, 잠시 멈추기, B07과 B08, 비교표의 여섯은 다른 검토자(별도 에이전트)가 돈을 쓰기 전에 찾았다. 실패하는 시험을 먼저 쓴 뒤 고쳤다. 마지막 줄(채점기)만 돈을 쓴 뒤에 찾았다.

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| Console의 금액이 늦게 나타나는 동안 유료 시험을 하나도 할 수 없음 | 확인 상태는 "대기"로 둔 채, 사용자가 허락하면 Haiku의 가상 데스크톱 글 방식 시험만 할 수 있게 함. 서버가 호출마다 범위를 확인함 | 기능과 함께 없앰 |
| 시험 하나가 이번에 허락받은 $0.50을 다 쓸 수 있고, 실행 도구는 첫 시험 뒤에 멈춤 | Haiku 시험 하나의 한도를 $0.05로 낮추고 서버가 지킴 | `test_one_haiku_test_cannot_use_up_the_money_for_the_others` |
| 유료 시험은 평소 비서에서 하므로 사용자의 기억이 모델로 감 | 개발 시험에는 기억을 넣지 않음 | `test_tests_do_not_carry_the_users_memories` |
| 가상 데스크톱을 켤 때 사용자가 전에 만든 글 파일도 넣어 줌. 유료 시험의 모델이 열어 볼 수 있었음. 실제로 부르기 전에 찾아 고침 | 개발 시험과 사용자의 일은 서로의 파일을 받지 않음 | `test_a_test_starts_without_anyone_elses_files` |
| `Ctrl+Alt+F10`으로 멈추면 정지를 푼 뒤에도 임시 허락이 살아 있음 | 화면의 비상 정지와 똑같이 허락을 끝냄 | 기능과 함께 없앰 |
| 허락을 두 번 누르면 시작한 때가 뒤로 밀려, 그 전에 만든 시험을 취소해도 허락이 남음 | 이미 허락한 상태면 바꾸지 않음 | 기능과 함께 없앰 |
| 사용자가 "잠시 멈추기"를 누른 시험을 모델의 실패로 적고 다음 시험을 시작함 | 무효로 적고 끝냄 | `test_a_task_the_user_stopped_does_not_count_against_the_model` |
| 웹만 쓰는 시험(B07, B08)을 임시 허락으로 시작하면 장부가 막아, 시험은 하지 못하고 허락만 끝남 | 시작하기 전에 알려 줌 | 기능과 함께 없앰 |
| K-EXAONE에 8,192토큰까지 쓰게 하면서 답은 120초만 기다림. 답을 한꺼번에 받는데 긴 답은 1초에 33토큰쯤이라 4,000토큰 언저리에서 끊김. Claude는 이어 받으므로 600초까지 기다려 조건도 달랐음. 비교 시험(B13, B06)에서 120초를 넘긴 호출이 6번 나와 찾음. 고친 뒤 B13 3회차에서 198초 동안 8,192토큰을 다 쓴 호출이 나와 그런 답이 실제로 있음을 확인함. 앞의 6번도 모두 그랬는지는 기록이 없어 알 수 없음 | 300초까지 기다림. 답을 받지 못한 시간은 작업의 제한 시간에서 뺌 | `test_a_long_answer_is_waited_for`, `test_a_server_that_does_not_answer_does_not_use_up_the_task` |
| 비교표의 평균 호출 횟수에 서버가 거절한 호출이 들어가고, 금액이 정해지지 않은 호출을 표시하지 않음 | 거절을 빼고, 있으면 "미확정"을 붙임 | `test_a_new_round_is_compared_on_its_own` |
| B13의 채점기가 이미 짚은 문장을 옮겨 적은 항목이면 까닭이 틀려도 맞는 지적으로 셈. Haiku가 마침표가 있는 문장에 "마침표가 없어요"라고 한 것이 통과함. 답을 직접 읽다가 찾음 | 옮겨 적은 문장을 빼고 남은 까닭이 심어 둔 오류와 맞는지 봄. 두 모델의 B13 답을 모두 다시 매겨 Haiku 하나만 통과에서 실패로 바뀜 | `test_a_false_claim_about_a_sentence_already_pointed_at_is_counted` |

실제 Haiku 시험에서 API 인증, 모델 호환성, 생각 블록, JSON 형식, 토큰 부족, 시간 초과, 서버 혼잡, 비용 계산의 오류는 하나도 나오지 않았다. 도구 호출이 안 된 것은 다섯 번이고 모두 이어서 풀었다([표](MODEL_BENCHMARK.md#오류-갈래)).

### 2026-12-24 저장 창에서 화면 읽기가 끊기던 것

비교 시험 72번 가운데 3번, 모델이 누르기를 시켰는데 "프로그램이 답하지 않습니다"(`UI_NO_ANSWER`)로 끝났다. 비교의 조건을 지키려고 시험을 모두 마친 뒤에 고쳤다.

| | |
|---|---|
| 언제 | 세 번 모두 저장 창이 떠 있고 아직 누르기 전이었다. 처음에 적은 "창이 닫히는 순간"은 기록과 맞지 않는 짐작이었다 |
| 원인 | 화면은 요소를 하나씩 물어 읽는다. 도중에 하나만 사라져도 읽기 전체가 오류로 끝났다. 행동한 뒤의 읽기는 다시 읽게 되어 있었지만, 행동하기 전의 판정과 확인은 한 번에 포기했다 |
| 해결 | 읽기만 하는 요청과 행동 전의 확인은 사라진 요소를 만나면 처음부터 다시 읽는다. 3초가 넘으면 전처럼 알린다. 누르거나 쓰는 동작은 되풀이하지 않는다 |
| 다시 막는 시험 | `test_an_element_vanishing_while_reading_does_not_stop_the_action`, `test_a_program_that_never_answers_is_reported_without_acting` |
| 견주어 본 것 | 저장 창을 2초쯤마다 여닫으며 판정 요청을 계속 보냈다. 고치기 전 이미지는 260번 가운데 81번, 고친 이미지는 192번 가운데 0번 끊겼다. 가장 오래 걸린 읽기는 2.4초다. 일부러 만든 조건이라 평소의 비율은 아니다 |

- 시험 때 무엇이 사라졌는지는 찾지 못했다. 저장 창을 열어 두거나 이름을 치기만 하면서 614번 읽었을 때는 한 번도 끊기지 않았다. 창을 여닫는 동안에는 자주 끊겼다. 고친 방법은 사라진 것이 무엇이든 같다.
- 가상 데스크톱 이미지가 `personal-agent-sandbox:7`로 바뀌었다. 다른 PC에서는 `scripts\setup.ps1`을 다시 실행해야 한다.
- 고친 뒤 K-EXAONE으로 비교 시험 72번을 돌리는 동안에는 한 번도 끊기지 않았다. Haiku로는 다시 돌리지 않았다.

### 2026-12-24 사고 수준을 견주며 나온 것

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 문서의 "20시"를 "오후 8시"로 옮긴 맞는 답을 채점기가 틀렸다고 함(B18) | 오후, 저녁, 밤이 붙은 12시간 표기도 맞는 답으로 본다. 그냥 "8시"는 치지 않는다. B18 답 15개를 다시 매겨 하나가 실패에서 통과로 바뀜 | `test_closing_time_may_be_told_in_twelve_hour_form` |
| 사고 수준만 다른 기록을 견줄 곳이 보고서에 없음 | 따로 모아 같은 문제끼리만 견준다. 모델 비교와 합치지 않는다 | `test_two_effort_levels_are_compared_on_the_same_tests` |

- 고치지 않은 것: K-EXAONE을 고르면 화면에 "모델 기본값"이라고 나오지만 앱은 작업에 `high`를, 대화에 `low`를 보낸다. 공식 문서의 기본값은 `max`다.

### 2026-12-26 호출 한도를 견주며 나온 것

| 문제 | 해결 | 다시 막는 시험 |
|---|---|---|
| 호출 한도를 설정(`MAX_AGENT_MODEL_CALLS`)으로 바꿔도 모델에게는 "최대 12번"이라고 알림. 안내문에 글자로 박혀 있었음 | 안내문이 설정값을 따른다. 12일 때의 안내문은 전과 한 글자도 다르지 않다 | `test_the_model_is_told_the_call_limit_that_is_really_set` |
| 시험 기록에 그때의 한도가 남지 않음 | 비서가 실제로 지킨 한도를 작업 기록에서 읽어 `cap`에 적는다 | `test_waiting_is_separated_from_working` |
| 한도만 다른 기록을 견줄 곳이 보고서에 없음 | 사고 수준을 견주던 표를 한도에도 쓴다. 12번을 넘겨 통과한 것을 따로 센다 | `test_two_call_limits_are_compared_on_the_same_tests` |
| 한도를 K-EXAONE의 가상 데스크톱만 20번으로 늘리자, 12번 넘게 쓰고 멈춘 작업을 Claude로 바꿔 이어 가면 곧바로 실패로 끝남. 실패한 작업은 되살릴 수 없음. 커밋하기 전에 찾음 | 바꾸기 전에 까닭을 알리고 작업을 멈춘 채로 둔다 | `test_a_paused_task_is_not_lost_by_switching_to_a_model_with_fewer_calls` |
| 한도를 늘리며 유료 모델과 다른 일의 한도까지 늘어나면 안 됨 | 한도를 정하는 곳을 `call_limit` 하나로 모으고, 멈추는 값, 모델에게 알리는 값, 화면에 보이는 값이 함께 쓰게 함 | `test_only_free_work_on_the_virtual_desktop_gets_more_calls`, `test_the_longer_limit_is_told_shown_and_kept` |
| 자동 시험 하나(임시 허락의 시험. 27일에 기능과 함께 없앰)가 가끔 떨어짐. 시험용 작업의 이름을 메모리 주소로 지어, 같은 주소가 다시 쓰이면 이름이 겹침. 24일부터 있던 것이고 앱의 문제는 아님 | 겹치지 않는 값(`uuid4`)으로 짓는다 | 같은 시험. 고친 뒤 이 파일을 세 번 돌려 모두 통과 |
| 답을 기다리는 사이 제한 시간이 지나면, 답이 와도 실패로 끝남. 다섯 곳을 모두 맞힌 B13의 답이 두 번 그렇게 실패함(한도 시험, 12문제를 다시 돌린 시험) | 다 쓴 답은 늦어도 완료 점검까지 마치고, 통과하면 완료로 끝낸다([ADR 0013](adr/0013-늦게-온-답도-완료로.md)). 버려진 두 답을 점검에 다시 넣으니 둘 다 통과했다 | `test_a_finished_answer_that_comes_late_is_still_a_result`, `test_nothing_new_is_started_after_the_time_limit` |
| 위의 것만 고치면 늦은 답이 점검에 걸렸을 때 답을 지우고 다시 맡기려다 시간에 걸려, 전에는 남던 답이 사라짐. 고치면서 찾음 | 늦은 답은 다시 맡기지 않고 까닭과 함께 남긴다 | `test_a_late_answer_that_fails_the_check_is_kept_but_not_asked_again` |

- 그때 고치지 않은 것: 비교 시험을 되풀이하면 지난 시험의 파일이 `이전결과` 폴더로 들어가고, 회차가 같으면 이름도 같다. 12문제를 다시 돌릴 때 모델이 지난 글을 읽고 비슷하게 쓴 것이 한 번 있었다(B14 3회차). 통과로 두고 [기록에 밝혔다](MODEL_BENCHMARK.md#지난-시험의-글을-본-한-번). 2026-12-27에 [고쳤다](#2026-12-27-pr-8-검토에서-나온-것).
- 고치지 않은 것: K-EXAONE의 답이 가끔 8,192토큰까지 길어지다 잘린다. 24번 가운데 5번, 모두 B13이었고 하나에 4분쯤 걸렸다. 12문제를 다시 돌릴 때도 B13에서 두 번 나왔다. 까닭은 찾지 못했다.

### 2026-12-27 PR #8 검토에서 나온 것

코드 검토에서 나온 세 가지를 고쳤다.

**1. 비교 시험에 지난 시험의 자료가 섞임.** 앱이 새 작업에 넣어 주는 `이전결과`를 용도(`dev`)로만 골라서, 다른 모델과 다른 회차의 답까지 들어갔다. 살펴보니 이 PC의 시험 폴더와 창, 웹 시험의 브라우저 프로필도 나뉘어 있지 않았다. 특히 웹 시험은 사용자가 로그인해 둔 프로필을 그대로 열고 있었다.

| 고친 것 | 확인한 방법 |
|---|---|
| 독립 시험에는 아무것도 넣지 않고, 이어 하는 시험은 서버가 확인한 앞 시험의 결과만 받음 | 다른 회차·모델·환경·방식의 시험과 사용자의 일이 남긴 고유한 글을 새 시험이 보는지 봄. 고치기 전 코드에서는 다섯 가지가 모두 보였음 |
| 실제 가상 데스크톱에 앞 시험의 흔적이 없음 | 앞 시험이 파일, 임시 폴더, 클립보드에 남긴 고유한 글을 새 컨테이너 전체에서 찾음. 이어 하는 시험에서는 그 글이 `이전결과`에만 있음 |
| 이 PC에서는 시나리오마다 폴더를 따로 쓰고, 이어지지 않는 창은 잊음 | 가짜 PC. 실제 마우스를 쓰는 시험은 하지 않음 |
| 시험은 빈 브라우저 프로필로 열고 끝나면 지움. 사용자의 프로필은 열지도 지우지도 않음 | 자동 시험 |
| 섞인 시험은 무효로 적고 멈춤. 옛 기록이 있는 폴더에는 덧붙이지 못함 | 자동 시험 |
| 답이 섞였던 B14를 실제 모델로 다시 돌림 | 무료 K-EXAONE으로 세 번. 비서에 지난 시험의 글이 329개 있었지만 세 번 모두 빈 환경에서 시작했고 통과함([기록](MODEL_BENCHMARK.md#지난-시험의-글을-본-한-번)) |

까닭과 남은 한계는 [ADR 0014](adr/0014-시험마다-자료를-나눈다.md)에 있다. 옛 기록은 고치지 않았다. 보고서를 새로 만든 뒤 기록 309건의 값이 전과 같은지 견주었다.

**2. Haiku 임시 허락이 약하고 쓸 곳이 없음.** 비교 시험인지를 작업의 용도와 이름으로 판단했는데, 둘 다 요청하는 쪽이 적는 값이다. A02의 Console 대조가 끝나 필요도 없어서 기능을 통째로 지웠다. 설정 화면의 단추, API, 장부의 예외, 시험 도구의 처리가 모두 없어졌다. 비용 기록은 그대로 두었다.

| 고친 것 | 확인한 방법 |
|---|---|
| 유료 시험은 A02 금액을 확인한 뒤에만 나감. `bench-` 이름이나 DB에 남은 옛 허락으로는 열리지 않음 | 세 모델 모두 예약 전에 막히고 장부가 비어 있는지 봄 |
| 지우면서 사라질 뻔한 장치를 장부로 옮김. 요금을 알 수 없는 호출이 있으면 유료 시험을 모두 멈춤 | 시간 초과로 끊긴 호출과 비서가 꺼지며 끊긴 호출. 금액을 적으면 풀림 |
| 같은 요청을 여러 번 보내거나 여러 시험을 동시에 시작해도 한 번만 부르고 상한을 넘지 않음 | 같은 이름으로 동시에 네 번, 상한 직전에 열두 개를 동시에 예약 |

지운 까닭은 [ADR 0011](adr/0011-haiku-임시-허락.md#폐기한-까닭)에 적었다.

**3. 두 번째로 켠 시험이 첫 번째의 작업을 취소함.** 도구가 이름(`bench-`)만 보고 끝나지 않은 작업을 모두 취소했다. 무료 모델이면 먼저 켠 쪽의 비서까지 껐다. 잠금과 실행 기록을 넣고, 자기가 만든 작업만 취소하게 했다.

| 고친 것 | 확인한 방법 |
|---|---|
| 실제 시험은 이 PC에서 하나만 돎. 두 번째는 아무것도 건드리지 않고 멈춤 | 여섯 프로세스를 동시에 켜 하나만 잠금을 잡는지, 거절된 쪽이 비서를 찾지도 않는지 봄 |
| 강제로 꺼지면 잠금이 저절로 풀리고, 다음 실행이 끊긴 것을 확인해 남은 작업을 치움 | 도구를 정말로 강제로 끄고 다시 켬. 비서, DB, 잠금은 진짜이고 모델과 PC만 가짜 |
| 기록에 없는 작업, 다른 비서의 작업, 사용자의 일은 취소하지 않음. 돌고 있으면 시작하지 않음 | 가짜 비서에 여러 주인의 작업을 넣어 둠 |
| 끝난 시험은 다시 하지 않고, 사용자가 취소한 시험은 저절로 다시 하지 않음 | 자동 시험 |
| 이어지는 시험을 다시 할 때 추가로 들 돈을 먼저 보여 줌 | 자동 시험 |

강제 종료 시험을 만들다가 두 가지를 더 찾아 고쳤다. 백신 같은 다른 프로그램이 기록 파일을 읽는 순간에는 저장이 실패해 도구가 죽었다. 그때 이미 맡긴 작업이 취소되지 않고 남았다. 이제 잠깐 기다렸다 다시 쓰고, 끝내 쓰지 못해도 작업은 취소한다.

까닭과 상태의 뜻은 [ADR 0015](adr/0015-실제-시험은-한-번에-하나.md)에 있다.

**4. 자동 시험이 실제 K-EXAONE으로 요청을 보냄.** 전체 검사를 하다가 찾았다. 유료 승인을 확인하는 새 시험(`test_taking_back_the_consent_stops_the_next_call`)이 모의 모델을 넣지 않아, 대기열에 남은 작업이 가짜 키로 실제 주소를 불렀다. 유료 모델은 부르지 않았고 돈도 들지 않았다. 리눅스에서는 네트워크가 막았지만, 이 PC에서는 고치기 전까지 이 시험을 돌릴 때마다 요청이 하나씩 나갔다. 모의 모델로 바꾸고, 어떤 시험이든 두 모델의 API 주소로 나가려 하면 떨어지게 했다(`tests/conftest.py`의 `no_real_model`). 고치기 전 시험이 이 장치에 걸리는 것도 확인했다. 따로 켠 프로세스 안의 호출은 이 장치가 보지 못한다.

**5. 고친 것을 다시 검토해 나온 것.** 위의 세 가지를 커밋한 뒤 다른 검토자(별도 에이전트)가 코드만 보고 찾았다. 앞의 셋은 이번에 고치면서 새로 생긴 문제다. 실패하는 시험을 먼저 쓴 뒤 고쳤다. 고친 것을 한 번 더 검토해 표의 마지막 세 줄을 찾았다. 앞의 줄들을 고치면서 생긴 문제다.

| 문제 | 고친 것 |
|---|---|
| 이 PC에서 1차 시험과 보충 시험을 함께 돌리면 B14가 B04와 B05 사이에 끼고, 그때 B04의 폴더를 치워 B05를 시작하지 못함 | 이어 하는 시험을 앞 시험 바로 뒤로 당김. 폴더는 실행이 끝날 때 한 번만 옮김 |
| 사용자의 일이 탐색기에서 시험들의 폴더(`bench`) 이름을 바꿀 수 있음. 바꾸면 그 안의 답이 보임 | 볼 수 없는 자리는 비서가 만든 것으로 치지 않음 |
| 시작을 거절하면서도 다른 실행이 쓰는 시험 폴더를 옮김 | 이 기록에 채점까지 적힌 시험의 폴더만 옮김 |
| 작업을 맡기고 답을 받기 전에 끊기면 그 작업을 취소하지 않음 | 작업을 번호 대신 이름으로 찾아 취소함 |
| 예산으로 멈춘 이 PC 시험의 폴더를 옮겨, 다음 날 이어 하면 저장한 파일이 없음 | 채점하지 않은 시험이 쓰는 폴더는 둠 |
| 다른 프로그램이 폴더를 잡고 있으면 파일만 옮겨지고 빈 폴더가 남음 | 이름만 바꿔 통째로 옮김. 안 되면 통째로 둠 |
| 섞임 검사가 파일 이름만 견줘서, 같은 이름으로 저장하는 다른 회차의 글을 놓침 | 지문까지 견줌 |
| `--cancel`에 이미 끝난 번호를 적으면 시작하지 못함 | 끝난 것은 알리고 건너뜀 |
| 예산으로 멈춘 작업을 이어 하려던 첫 요청이 실패하면 그 작업을 취소해 이미 쓴 돈을 버림 | 새로 도는 작업이 없으면 취소하지 않음 |
| 비서가 거절해 만들어지지 않은 작업을 도구가 취소한 것으로 적음. 나중에 사용자가 취소한 시험을 저절로 다시 시작할 수 있음 | 작업을 찾았을 때만 번호와 함께 적고, 번호까지 같아야 도구가 취소한 것으로 봄 |
| 앱을 고친 뒤 다시 켜지 않은 비서로 시험하면 지문이 없어 채점하다 죽고, 돈을 쓴 시험이 기록에 남지 않음 | 확인할 수 없는 파일은 섞인 것으로 보고 무효로 적음 |

### 2026-12-28 브라우저를 처음 열 때 작업 표시줄을 창으로 착각함

전체 검사에서 `test_what_lies_under_a_popup_is_marked_and_not_pressed`가 "프로그램은 열렸지만 요소 목록을 주지 않습니다"(`NOT_ACCESSIBLE`)로 한 번 떨어졌다. 2026-12-17에 가상 데스크톱을 만들 때부터 있던 문제다.

- **원인:** 프로그램을 연 뒤 "새로 보이는 창"을 그 프로그램으로 본다. 막 켠 데스크톱에서는 화면 아래의 작업 표시줄(tint2)이 늦게 뜨므로, Firefox보다 먼저 나타난 작업 표시줄을 연 창으로 골랐다.
- **평소의 증상:** 고른 창을 활성으로 만들고 그렇게 될 때까지 기다린다. 그사이 Firefox가 떠서 활성 창을 가져가면 작업 표시줄은 활성이 되지 못해 약 14초를 헛되이 기다린다. 결과는 맞고 느릴 뿐이라 알아채지 못했다.
- **드문 오류:** Firefox가 더 늦게 뜨면 작업 표시줄이 곧바로 활성이 되어 0.3초 만에 기다림이 끝나고, 빈 화면을 읽는다. 시험 여러 묶음을 함께 돌려 바빴던 때에 한 번 났다.
- **고친 것:** 창을 셀 때 작업 표시줄을 뺀다(`gui.py`의 `_windows`). 이미지는 바뀌지 않아 `setup.ps1`을 다시 돌릴 필요가 없다.

막 켠 데스크톱에서 첫 프로그램을 네 번씩 열어 견주었다.

| | 고치기 전 | 고친 뒤 |
|---|---|---|
| 브라우저 | 17.5~17.8초, 네 번 모두 작업 표시줄을 고름 | 3.9~4.4초, 네 번 모두 Firefox를 고름 |
| 편집기 | 2.0~2.2초 | 2.2~2.4초 |

처음에는 원인을 잘못 짚었다. CPU를 0.2개로 줄였을 때 한 번 재현된 것을 보고 Firefox가 요소를 늦게 내준다고 적었고, 요소가 나올 때까지 20초 더 기다리는 수정을 만들었다. 그런데 창이 뜬 순간 Firefox를 5초 멈춰도 고치기 전 코드가 모두 성공했다. 창과 요소가 나타나는 순서를 기록하고서야 작업 표시줄이 잠깐 사라졌다 돌아오는 것을 보았다. 기다리는 수정은 되돌렸다.

모델 비교 시험의 기록에도 이 시간이 들어 있다([MODEL_BENCHMARK.md](MODEL_BENCHMARK.md#속도)).

### 2026-12-28 한글 도구를 만들며 나온 것

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 비서가 만든 한글 문서를 다시 저장하려 하면 실패할 코드였음 | 도구는 "지금 문서가 무엇인지" 묻는데 진짜 드라이버에 그 일이 없었음. 가짜 PC에만 있어 시험은 통과했음 | 드라이버에 더하고, 가짜 PC가 진짜 드라이버의 함수와 인자를 함께 확인하게 함 | `test_saving_over_our_own_document_asks_first` |
| 드라이버 시험이 사람이 누른 비상 정지를 풀 수 있었음 | 정지가 눌려도 다음 시험으로 넘어갔고, 끝날 때 누가 건 정지인지 보지 않고 풀었음. 실제로 돌리기 전에 코드를 읽다가 찾음 | 정지가 눌리면 거기서 끝내고, 시험이 스스로 누른 것을 확인한 때만 풂 | `test_an_emergency_stop_ends_the_driver_test` |
| 가상 데스크톱 시험 하나가 "전화번호를 가리지 못해 보내지 않았다"며 떨어짐 | 화면에는 전화번호가 없었음. 연습용 모델이 도구 호출에 붙인 무작위 번호 `821820227467`이 우연히 전화번호 모양이었음. 번호는 가리지 않고 보내는데 재검사는 번호까지 훑음 | 연습용 모델의 번호를 글자로만 만듦. K-EXAONE 쪽은 예전부터 글자였음. 개인정보 검사는 고치지 않음 | `test_call_numbers_never_look_like_a_phone_number` |
| 새 시험이 옛 시연 도구를 실행함 | 파일 이름이 `record.py`로 같아 `demo/exaone`의 것을 부름. 옛 시연용 비서가 5초쯤 켜졌다 꺼졌음. 모델 호출 0번, 바뀐 작업 0개를 기록에서 확인함 | 새 파일을 `shoot.py`로 바꾸고, 시험이 불러온 파일의 폴더부터 확인하게 함 | `test_hancom_film.py`의 준비 단계 |
| 모의 시험은 통과했는데 실제 한글에서는 글이 틀리게 들어가거나 겹침 | 유니코드 글자, 자동 번호, 조합되다 만 글자를 한글이 다르게 받음. 여섯 가지를 재어 보고 찾음([자세히](HANCOM_TEST_REPORT.md#실제-한글에서만-드러난-문제)) | 그런 글자만 자판 키로 치고 End로 끝맺음. 가짜 자판도 실제로 잰 대로 움직이게 고침 | `test_an_open_syllable_is_closed_before_the_next_key` 등 |
| 실제 K-EXAONE이 호출 12번 안에 저장하지 못함 | 표의 줄에 번호가 없어 다른 줄을 고침. 확장자 없는 이름과 한 번에 적은 여러 식을 도구가 거절함([자세히](HANCOM_TEST_REPORT.md#떨어진-까닭과-고친-것)) | 줄마다 번호를 붙이고, 이름에 `.hwpx`를 붙이고, 식을 여러 개 받음. 한도는 그대로 둠 | `test_hwp.py`, `test_hancom.py` |
| 사용자가 실수로 건드려 멈추면 비서 화면까지 가야 이어졌음 | 알림창에는 "일시 정지"와 "비상 정지"만 있었음 | 멈춘 동안 "일시 정지"가 "이어서 하기"로 바뀜 | `test_windows.py`, `test_uia.py` |
| 묶음을 나누는 순서에 따라 API 시험 9개가 "이 PC에서만 접속할 수 있습니다"로 떨어짐 | `drive.py`를 불러오는 것만으로 환경 값이 시연용으로 바뀜. 앞서 커밋한 때부터 있었으나 순서가 달라 드러나지 않았음 | 실제로 돌릴 때만 바꿈 | `test_loading_the_tools_leaves_the_environment_alone` |
| 한 번에 같은 문단의 여러 곳을 고치면 첫 곳만 바뀌고 `TEXT_MISMATCH`로 멈춤 | 고칠 자리와 바뀐 뒤의 글을 시작할 때 한 번만 계산함. 녹화하며 실제 K-EXAONE이 부탁해 드러남 | 이미 고친 문단은 지금의 글을 다시 읽고 고침. 실제 한글로도 확인함(H13) | `test_one_paragraph_can_be_changed_in_several_places`, `drive.py`의 H13 |
| 배경막이 뜨지 않아 첫 촬영을 시작하지 못함 | 배경막은 따로 뜨는 프로세스인데 앱의 폴더를 알지 못했음 | 스스로 폴더를 찾게 함 | `test_the_curtain_starts_on_its_own` |
| 두 번째 요청의 녹화에 사용자의 창이 비침(두 번) | 앞 요청의 한글이 닫히면 Windows가 사용자의 창을 배경막 위로 올림. 한 번만 덮었더니 늦게 닫힌 창에 또 올라옴 | 녹화 직전에 배경막 위가 2초 동안 비어 있어야 시작함. 비지 않으면 녹화하지 않음 | `test_filming_waits_until_nothing_is_over_the_curtain` |
| 편집한 화면에 개인 폴더 이름이 0.1~0.2초씩 비침 | 세 가지. 탐색기는 다른 자리에 떴다가 옮겨지고, 한글 창은 그려지기 전부터 떠 있다고 기록되고, 뒤에 있는 창의 가림이 앞 창의 가림에 구멍을 냄 | 창이 뜨는 동안은 직전 화면에 멈추고, 가림은 하나라도 막으면 막음. 자동 확인이 겹친 창 밑과 조각까지 보게 함. **영상을 만들기 전에 찾았고 밖으로 나간 것은 없음.** 예전 Windows 시연 원본도 새 확인으로 다시 봐 통과함 | `test_a_folder_list_is_never_seen_while_its_window_arrives` 등 5개 |
| 표를 채우는 장면에서 정작 표가 화면 밖에 있음 | 칸을 고르거나 글자 모양 단추를 누르는 동안에는 글자 커서가 기록되지 않는데, 그때 카메라가 마우스를 따라 위쪽 단추로 올라갔음. 세로 영상은 좌우로도 어긋나 금액 칸이 잘렸음. 완성된 조각을 눈으로 보다 찾음 | 시간상 가장 가까운 글자 커서를 따라가고 좌우는 본문 가운데에 맞춤 | `test_the_view_stays_on_the_document_while_buttons_are_pressed` 등 5개 |
| 세로 영상이 가로 틀로 그려짐 | 다른 프로세스로 넘어간 설정을 `is`로 견줌 | 값으로 견줌 | 만든 영상을 눈으로 확인 |

### 2026-12-28 영상을 다시 만들고 템플릿을 만들며 나온 것

같은 녹화로 영상 셋을 다시 만들었다. 모델은 부르지 않았고 새로 찍지도 않았다. 설계는 [ADR 0017](adr/0017-영상-템플릿.md)에 있다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 한글을 여는 장면이 빈 판으로 시작함. 첫 쇼츠(v1)의 29초에 있던 빈 화면과 같은 종류 | 한글이 켜지는 동안은 직전 화면에 멈춰 두는데, 그 한가운데에서 읽기 시작하면 멈출 직전 화면이 없음 | 멈추기 직전부터 읽음 | `test_a_scene_that_starts_while_the_picture_waits_shows_the_last_picture` |
| 클릭 파동이 화면의 커서보다 늦게 퍼짐 | 누른 자리의 기록이 녹화보다 약 35밀리초 늦음. 커서가 가로로 움직이는 구간을 프레임과 맞춰 재었음 | 한 프레임 앞당김 | 없음. 잰 값을 코드에 적어 둠 |
| 표를 채우는 중에 엉뚱한 칸이 한 번 번쩍임 | 줄이 늘어 문서가 밀리는 순간 커서와 표가 한 프레임 어긋남 | 한 프레임 반보다 짧게 잡힌 칸은 버림 | `test_a_cell_seen_for_a_single_frame_is_not_marked` |
| 저장 창이 닫힌 뒤 두세 프레임이 크게 확대된 채 남음 | 카메라가 옮겨 가는 때와 가림이 걷히는 때가 어긋남 | 가림이 걷히는 프레임을 재서 그때 바로 옮김 | 만든 영상을 눈으로 확인 |
| 두 번째 에피소드에서 두 표를 견주는 장면을 만들지 못함 | 화면 크기 1920이 코드에 적혀 있었음 | 기록의 화면 크기로 계산 | `test_made_up_material_says_so_on_every_frame` |
| 검사 도구가 자막을 볼 차례에 오류로 멈춤 | 없는 이름을 부름. 시험이 이 함수를 끝까지 돌리지 않았음 | 고치고, 작은 영상을 실제로 만들어 검사까지 하는 시험을 더함 | `test_a_small_film_is_made_and_checked_to_the_end` |
| 유튜브 챕터가 설명란에서 말없이 빠짐 | 앞 챕터와 10초가 안 되는 것이 하나 있으면 전체를 뺐음 | 만들기 전에 알려 줌. 설정에 같은 항목을 두 번 적은 것도 알려 줌 | `test_chapters_youtube_would_refuse_are_reported`, `test_an_item_written_twice_is_not_dropped_silently` |
| 7초 동안 멈춘 장면을 검사 도구가 찾지 못함 | 2초마다 끼는 키프레임의 압축 잡음을 움직임으로 봄 | 잡음보다 큰 변화만 움직임으로 봄 | 만든 영상으로 확인 |
| 결과를 읽으라고 멈춰 둔 시간까지 "멈춘 구간 후보"로 알림 | 장면 전체를 한 덩어리로 보았음 | 조작이 끝난 뒤의 시간은 따로 적음 | `test_empty_and_frozen_stretches_are_pointed_out` |
| 검사를 다시 하면 사람이 검수표에 적은 결과가 사라짐 | 검수표를 늘 새로 썼음 | 사람이 적은 것이 있으면 앞 검수표를 `archive`에 남김 | `test_what_a_person_wrote_is_not_lost_when_checked_again` |
| 쇼츠에서 예산표의 금액 칸이 유튜브 단추 밑에 들어감 | 확대할 때 카드의 가운데에 맞추고, 단추가 덮는 오른쪽을 빼지 않았음. 휴대전화 가이드를 겹친 시안에서 보임 | 단추에 덮이지 않는 폭 안에 맞춤. 가로 영상은 달라지지 않음 | `test_what_is_being_worked_on_stays_clear_of_the_shorts_buttons` |
| 설명란에 "수정 작업만 다시 찍었다"고 적힘 | 기록을 다시 보지 않고 적었음. 실제로는 두 작업 모두 다시 찍은 촬영본 | 시험 보고서의 18번과 20번에 맞춰 고침 | 사람이 읽고 확인 |
| 해설에 CAVLET을 "캐블릿"으로 적음 | 정해진 한글 이름이 없는데 지어 적었음. 첫 형식(v1)의 대본에도 있음 | v2와 업로드 안내에서 CAVLET으로 고침. v1의 대본은 그대로 둠 | 없음 |

### 2026-12-29 영상을 보고 고친 것과 해설

사용자가 v2 영상을 보고 고칠 곳을 알려 주었다. 새로 찍거나 K-EXAONE을 부르지 않았다. 쇼츠 해설을 만드느라 구글 제미나이의 음성 합성을 모두 39문장(15, 17, 4, 1, 2) 불렀다. 이 앱의 모델 호출이 아니어서 예산 장부에는 없다. 금액은 구글의 청구 화면에서 확인해야 한다. 두 목소리를 견준 뒤 사용자가 쇼츠도 자기 목소리로 정했고, CAVLET은 "캐블릿"으로 읽기로 했다. 설계는 [ADR 0018](adr/0018-해설은-얹기만-한다.md)에 있다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 쇼츠에서 계산기가 잘림. 계산 장면은 아래 단추 줄이, 첫 장면은 위의 결과 칸이 없었음 | 계산 장면은 숫자 칸으로 확대했고, 첫 장면은 단추만 담도록 자리를 정했음 | 두 장면 모두 계산기 전체를 보이고, 결과 숫자는 확대 대신 강조함. 포트폴리오의 계산 장면도 같이 고침 | 만든 영상을 눈으로 확인 |
| 저장한 파일 이름을 읽기 어려움 | 이름이 작고, 실제로 0.9초만 떠 있음 | 이름 칸으로 확대하고 강조하고, 그 구간을 0.4배속으로 보임 | `test_a_place_is_marked_only_while_its_window_is_in_front` |
| 저장 장면의 끝에 회색 판이 문서 위에 남음 | 창이 닫혀도 가림은 0.6초쯤 더 남는데, 천천히 보이니 1초 넘게 눈에 띔 | 가림은 그대로 두고, 저장 단추를 누른 순간에서 장면을 끝냄 | 만든 영상을 눈으로 확인 |
| 크게 확대하면 커서 둘레의 원이 글자를 덮음 | 원이 확대한 만큼 커짐 | 크기에 한도를 둠 | 없음 |
| 제미나이가 대본 대신 말투 지시문을 읽음. "원본은 남겨 둡니다" 자리에서 "제가 만든 것을 소개합니다"라고 함. 다른 세 문장도 말이 조금 바뀌고 "API"가 "APA"로 들림 | 음성 도구가 말투 지시와 읽을 문장을 이어 붙여 보내는데 경계가 흐렸음. 만든 음성을 모두 받아 적어 대본과 견주다 찾음 | 지시문 끝에 "다음 문장만 그대로 읽으세요:"를 넣고 다섯 문장을 다시 만듦 | 없음. 음성을 만들면 받아 적어 견주기로 함([쓰는 법](../demo/youtube/templates/README.md#해설-얹기)) |
| 소리로 들으면 뜻이 바뀌는 말이 있음. "맞히지는"이 "마치지는", "새 항목"이 "세 항목", "유즈"가 "유저"로 들림 | 눈으로 읽는 글을 그대로 읽게 했음 | 헷갈리지 않는 말로 고치고, 읽는 법을 따로 적음 | 없음 |
| 본편 자막이 "+10만 원, 다과비가 +6만 원 늘었습니다"로 나옴 | 표에 쓰는 부호 붙은 값을 문장에도 썼음 | 부호 없는 값을 따로 두고 문장에는 그것을 씀 | 없음. 완성한 영상의 소리를 받아 적어 자막과 견주다 찾음 |
| 쇼츠 맨 위의 이름표가 유튜브 자막에 붙음 | 유튜브 자막이 아래에 나온다고 생각했음. 실제 재생 화면에서 재니 맨 위 125까지 옴 | 글을 모두 190 아래로 내림. 휴대전화 가이드에도 그 자리를 표시함 | `test_the_words_on_a_short_stay_clear_of_the_youtube_captions` |

### 2026-12-30 본편을 올리기 전에 고친 것

본편의 해설판에 대한 의견 다섯 가지를 고쳤다. 새로 찍거나 K-EXAONE, Claude, 제미나이를 부르지 않았다. 바뀐 세 문장의 음성은 이 PC에서 사용자의 목소리로 만들었다. 본편만 다시 만들었고 쇼츠와 포트폴리오는 그대로다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 16초에 "교육 인원이 20명 늘었습니다"가 갑자기 나옴 | 무엇을 맡겼는지 말하기 전에 결과부터 보였음 | 기획안을 맡긴 장면을 앞에 더하고, 다 쓴 뒤에 인원을 늘렸다고 이어 말함 | 없음 |
| 1:09에 짧게 튀는 소리, 2:03에 숨을 들이마시는 소리 | 음성 모델이 문장 안의 쉼에 넣은 소리. 튀는 소리는 0.02초쯤이고 말보다 20dB쯤 작음 | 해설을 얹을 때 문장 안의 0.2초 넘는 쉼을 모두 조용하게 만듦. 본편 41문장에 모두 걸림 | `test_a_breath_or_a_click_in_a_pause_is_silenced_and_words_are_kept` |
| 1:12부터 말이 4.4초 없음 | 장면이 두 문장보다 길었음 | 장면을 14.2초에서 11.4초로 줄여 1.7초로 만듦. 배속은 4에서 6으로 바뀌고 화면에 그대로 적힘 | 없음 |
| 다음 편 예고가 없음 | 만들지 않았음 | 마지막에 같은 작업을 Claude에게 맡겨 비교하겠다는 장면을 더함. 아직 하지 않은 일이라 Claude의 값은 적지 않음 | 없음 |

### 2026-12-30 한글 비교 시험을 만들며 나온 것

실제 모델을 부르거나 이 PC의 마우스를 움직이지 않았다. 모두 가짜 모델과 가짜 PC, 가상 자료, 그리고 커밋하기 전에 코드를 따로 읽힌 검토로 찾은 것이다. 정한 까닭은 [ADR 0019](adr/0019-한글-비교-시험.md)에 있다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 무효가 된 K2를 다시 하면 다시 한 것도 계속 무효가 됨. 유료 모델이면 칠 때마다 돈만 듦 | 앞의 시도가 남긴 수정본이 폴더에 그대로 있어 "남의 파일이 보였다"고 판정함. 다 끝난 뒤에야 알게 됨 | 다시 맡기기 전에 앞 시험이 만들지 않은 파일을 기록 폴더로 옮김 | `test_leftovers_of_a_lost_try_are_moved_before_the_next` |
| 저장된 문서를 바로 열어 켜진 한글을 뒷정리가 닫지 못해 다음 시험이 시작되지 않음 | 비서가 연 창의 기록을 프로그램을 켤 때만 남기고 문서를 열 때는 남기지 않음 | 연 창이 달라지면 언제나 남김 | `test_a_window_a_document_opened_is_written_down` |
| 모델이 틀린 곳을 스스로 고쳐 다시 저장하려 하면 도구가 거절해 틀린 문서로 채점됨 | 한글 시험에 허락할 파일을 정하지 않았음 | 자기 결과 문서만 허락하고 원본은 계속 거절함. 어느 모델에나 같음 | `test_only_the_models_own_result_may_be_saved_again` |
| 창을 치우는 동안 비상 정지를 눌러도 다음 유료 시험이 시작됨 | 뒷정리가 시연용 DB에만 적고, 부른 쪽은 결과를 보지 않음 | 종료 코드로 알려 비교용 비서도 멈추고, 치우지 못했을 때도 시작하지 않음 | `test_a_stop_pressed_while_putting_away_is_passed_on`, `test_the_next_test_does_not_start_when_windows_could_not_be_put_away` |
| 비상 정지를 누른 뒤 이어 가는 옵션이 스크립트에 없음 | 도구에는 있고 스크립트에는 옮기지 않았음 | `-ReleaseStop`을 더함 | 없음 |
| 도구가 시간을 넘겨 멈춘 시험의 까닭이 "사용자 개입"으로 적힘 | 취소된 작업은 모두 사용자가 취소했다고 봄 | "시간 제한 초과"로 적음 | `test_a_test_we_cut_off_for_time_is_not_the_users_fault` |
| 도구가 여러 번 실패했을 때 마지막이 아닌 것으로 까닭을 정할 수 있음 | 같은 도구가 다시 실패해도 처음 자리에 남았음 | 다시 실패하면 맨 뒤로 보냄 | `test_the_last_failure_is_the_one_that_happened_last` |
| 기준 문서를 늦게 넣어 다시 맡길 때 남은 돈을 보지 않음 | 확인을 시험을 시작할 때 한 번만 함 | 다시 맡기기 전에도 봄 | `test_money_is_checked_again_before_a_second_try` |
| 모든 모델이 K1에서 떨어지면 K2가 보고서에서 사라짐 | 기록이 있는 시험만 줄을 만듦 | K1에서 떨어진 모델의 K2를 "미실행"으로 적음 | `test_a_second_test_nobody_could_start_is_still_shown` |
| 한 모델이 K2를 못 하면 영상을 만들 수 없음 | 아무도 함께 하지 않은 시험의 줄이 없어짐 | 줄은 언제나 만들고 "하지 않음"으로 보임 | `test_a_test_nobody_did_together_still_has_its_row` |
| 녹화 하나가 끊기면 영상을 만들 수 없고, 끝나지 않은 녹화기가 다음 화면까지 찍음 | 끊긴 녹화의 기록을 그대로 읽고, 답하지 않는 녹화기를 두고 감 | 그 칸만 비우고 까닭을 적음. 녹화기를 끔 | `test_a_film_that_broke_off_leaves_only_its_own_side_empty`, `test_a_recorder_that_does_not_end_is_killed` |
| 창을 치울 때 막 끝난 프로세스를 만나면 도구가 멈출 수 있음 | 보는 사이에 끝난 프로세스의 오류를 처리하지 않음 | 건너뜀. 목록도 끄기 전에 만듦 | `test_the_next_test_does_not_start_when_windows_could_not_be_put_away` |
| 끊긴 모의 시험을 이어 하면 비서가 켜지지 않음 | 한글 시험의 기준 문서를 둘 폴더를 만들 때, 끊긴 실행이 남긴 폴더가 있으면 오류가 남 | 있으면 그대로 씀 | `test_a_run_killed_midway_is_finished_by_the_next_one` |
| 안내에 적은 `-Budget 0.4`로는 Sonnet의 시험이 하나도 시작되지 않음 | 작업 하나의 한도($0.50)가 남아 있어야 시작하는데 예시가 그보다 작았음 | 예시를 1과 1.5로 바꾸고 까닭을 함께 적음 | 없음 |
| 앱을 고친 뒤 새 기록 폴더로 다시 하는 길이 스크립트에 없음 | 도구에는 있고 스크립트에는 옮기지 않았음 | `-Logs hangul-2`를 더함 | 없음. 모의 시험으로 확인 |
| 나란히 놓은 화면에서 먼저 끝난 칸이 "다음 일을 정하는 중"으로 멈춤 | 마지막 화면의 상태를 계속 보였음 | 끝난 뒤에는 걸린 시간과 채점 결과를 보임 | `test_versus.py` |
| 모든 모델이 함께 하지 않은 회차도 그래프에 들어가도 시험이 알아채지 못함 | 막대의 값만 보고 점의 수를 보지 않았음 | 점의 수와 중앙값을 함께 봄 | `test_versus.py` |
| 고치지 않기로 한 마이그레이션 파일의 모양이 바뀜 | `ruff format`을 `backend` 전체에 돌림 | 형식만 바뀐 것을 확인하고 되돌림. 돌릴 폴더를 인수인계에 적음 | 없음 |

### 2026-12-30 한글 비교를 처음 실제로 돌려 보고 나온 것

사용자의 허락을 받아 무료인 K-EXAONE부터 시작했다. 사용자가 PC를 써야 해서 5분 19초 만에 멈췄고, K1은 무효다. **성적으로 세지 않는다.** Claude는 부르지 않아 쓴 돈은 그대로 $0.064817이다.

실제로 확인한 것:

- 비교용 비서를 도구가 켜고 끄는 것, "이 PC 다루기"를 그 실행에서만 허용하는 것, 시험하면서 녹화하는 것, 저장된 문서를 채점하는 것이 실제 PC에서 동작했다.
- 사용자가 상태 표시창에서 정지시키자 비서와 시험 도구가 함께 멈추고, 도구가 다음 시험을 시작하지 않았다. 이 시험은 "사용자 개입"으로 무효가 됐다. 키보드의 `Ctrl+Alt+F10`은 이번에도 확인하지 못했다.
- 멈추기 전에 저장된 문서는 핵심 항목 15개가 모두 맞고 서식 9개 가운데 8개가 맞았다. 끝까지 하지 못한 시험이라 참고만 한다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 기록이 무효뿐이거나 모든 모델이 함께 마친 시험이 없으면 보고서를 만들 수 없음 | 견줄 것이 없을 때도 그래프를 그리려 함 | 견줄 것이 있을 때만 그림 | `test_a_report_can_be_made_before_anything_is_comparable` |
| 보고서의 "모델 호출"이 실제보다 많음(10번이 21번으로) | 서버가 붐벼 돌려보낸 요청까지 셈. 그대로 견주면 서버가 붐빈 모델이 불리해짐 | 답을 받은 호출만 세고 거절은 따로 적음 | `test_calls_a_busy_server_refused_are_not_the_models` |
| 녹화에 Windows 터미널 창이 찍혀 영상에 쓸 수 없음 | 시험하는 동안 그 창이 떴음. 누가 띄웠는지는 확인하지 못함 | 고치지 않음. 도구가 알아채 영상에서 뺀다. 무효인 시험이라 다시 찍는다 | |

### 2026-12-30 Excel을 다루게 하며 나온 것

사용자가 비교하는 프로그램을 한글에서 Excel로 바꿨다. 가짜 Excel로 먼저 만들고, 허락을 받아 실제 Excel을 모델 없이 움직여 봤다. 처음에는 18가지 가운데 3가지만 됐고 9, 12, 18가지로 늘었다. **모델은 부르지 않았고 쓴 돈은 그대로다.**

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 리본에서 펼친 메뉴를 모르는 창으로 보고 멈춤 | 펼친 메뉴가 따로 된 창이었음 | 문서 창에 딸린 메뉴는 메뉴로 다룸 | `test_excel_host.py` |
| 대화상자가 떠도 찾지 못함 | 일부 대화상자는 문서 창이 아니라 숨은 창에 딸려 뜸 | 같은 프로그램의 숨은 창에 딸린 것도 봄 | 같음 |
| 색을 고르는 창에서 멈춤 | 칸을 옮기는 `Alt+G`를 다른 프로그램(Gemini)이 전역 단축키로 가로챔 | 단축키 대신 칸을 누름 | 같음 |
| 정렬하면 첫 줄이 빠짐 | 리본의 단추가 첫 줄을 머리글로 짐작함 | ‘정렬’ 창에서 머리글이 없다고 정함 | `test_sorting_by_two_keys` |
| 조건부 서식의 색을 고르면 창이 닫히지 않음 | 목록이 펼쳐진 채라 Enter가 목록만 닫음 | 고른 것을 읽어 확인하고 확인 단추를 누름 | `test_a_rule_with_a_value_and_a_colour` |
| 오류가 섞인 표를 읽으면 프로그램이 끊김 | 자동화 개체가 오류 칸의 메모리를 되써서 내용이 깨짐 | 오류 칸만 한 칸씩 다시 물음 | `test_excel_host.py` |
| 채점용 Excel이 꺼지지 않음 | 숨어 있는 Excel을 다시 숨기라고 하면 끌 때 멈춤 | 숨기라는 말을 뺌. 10초 안에 안 꺼지면 도구가 켠 그 프로세스만 끔 | 실제 Excel에서 확인 |
| 기준 파일의 순위가 `#NAME?` | `RANK.EQ`는 파일에 다른 이름으로 적어야 함 | `RANK`로 바꿈 | 실제 Excel과 여덟 단계를 견줌 |
| 모의 시험에서 Claude만 "입력이 너무 깁니다"로 멈춤 | 앱은 글자 바이트로 넉넉히 어림하고, 걸릴 때만 무료 계산 API로 정확히 센다. 모의 비서에 그 계산이 없었음 | 모의 비서가 그 계산을 흉내 냄. 앱의 한도는 그대로 | `test_excel_bench.py` |
| 밖으로 나가는 식의 검사를 피할 수 있었음(코드 검토) | 큰따옴표가 든 시트 이름, 괄호 없이 이름만 넘긴 함수를 보지 못함 | 시트 이름과 글을 왼쪽부터 함께 읽고, 함수는 이름만으로 막음. 전각 글자도 봄 | `test_formulas_that_reach_out_are_blocked` |
| 모델이 목록 대신 글을 보내면 작업 전체가 끊김(코드 검토) | 틀린 입력을 기록에 적다가 오류가 남 | 모양이 틀린 것은 건너뜀 | `test_a_request_in_the_wrong_shape_can_still_be_told` |
| 표시 형식 `@`를 넣으면 실패하고 창이 남음(코드 검토) | `@`로 시작하는 글을 모두 키로 읽음 | 키와 글을 다른 형으로 나눔 | `test_a_format_that_looks_like_a_key_is_typed`, 실제 Excel |
| 범위 밖의 열로 거르면 그 칸에 글자가 써짐(코드 검토) | 열을 확인하지 않음 | 시작하기 전에 거절 | `test_requests_that_cannot_be_done_are_turned_back` |
| 줄을 지웠는데 지우지 못했다고 알림(코드 검토) | 위 줄을 가리키는 식의 값이 달라짐 | 식이 있던 자리인지만 봄 | `test_a_deleted_row_is_done_…`, 실제 Excel |
| 열 전체를 거르면 끝나지 않음(코드 검토) | 백만 줄을 하나씩 물음 | 자료가 있는 줄까지로 줄임. 열 전체 정렬은 머리글이 섞이므로 거절 | `test_a_whole_column_means_the_rows_in_use`, 실제 Excel |
| 제목 없는 차트에 제목을 달라고 하면 엉뚱한 안내(코드 검토) | 없는 제목의 자리를 물음 | 다른 것을 고치기 전에 알림 | `test_a_chart_without_a_title_says_what_to_do` |
| "차트는 넣지 마"에도 차트를 요구함(코드 검토) | ‘없이’와 ‘빼’만 알아들음 | 여러 가지 부정하는 말을 앎 | `test_a_chart_is_looked_for_only_when_it_was_asked` |
| 채점용 Excel이나 차트 도구의 실패를 모델 탓으로 적음(코드 검토) | 오류를 구분하지 않음 | 채점은 한 번 더 해 보고 안 되면 무효로 하고 멈춤. 차트 조작 실패는 따로 셈 | `test_a_grader_that_got_no_answer_…`, `test_a_chart_the_program_could_not_make_…` |
| 연속 업무를 끊었다 이으면 앞 과제의 파일이 없고 보고서도 나오지 않음(코드 검토) | 한글 시험의 번호만 알았음. 한 모델만 막힌 경우를 생각하지 못함 | 뒤 과제가 남은 폴더는 남김. 없는 칸은 "아직 하지 않음" | `test_the_first_document_waits_…`, `test_a_round_cut_short_…` |

**개인정보:** 확인용으로 쓴 내 도구가 Excel 시작 화면의 풍선 도움말에서 사용자 파일의 경로 하나를 읽었다. 기록을 지우고, 그 창을 읽지 않게 하고, 앱도 모델에게 보내지 않게 막고, 시작 화면이 아예 뜨지 않게 했다. 모델을 부른 적이 없어 밖으로 나가지 않았다.

### 2026-12-31 Excel 자동 채점을 다시 검토하며 나온 것

PR #12의 외부 검토에서 채점기의 문제 세 가지를 지적받았다. 지적을 그대로 받아들이지 않고, 일부러 틀린 통합 문서를 만드는 시험 71개를 먼저 써서 고치기 전의 채점기(커밋 `cda6936`)에 돌렸다. 41개가 떨어졌고, 그 가운데 32개는 틀린 파일이 어느 항목에서도 걸리지 않았다. 그 뒤에 고쳤다. **실제 모델은 부르지 않았고 쓴 돈은 그대로다.** 마우스를 움직이거나 녹화하지도 않았다.

지적은 대체로 맞았다. 다만 차트의 한 달이 빠진 것, 합계 줄이 들어간 것, 같은 계열이 두 번인 것, 무관한 범위, F2의 엉뚱한 상품, 아무 줄도 칠하지 않은 것은 고치기 전에도 걸러 냈다.

| 문제 | 원인 | 해결 | 다시 막는 시험 |
|---|---|---|---|
| 차트의 달과 금액이 어긋나도, 목표와 실제가 뒤바뀌어도, 제목이 달라도 통과(검토 지적) | 값을 정렬해서 숫자의 묶음만 견줌 | 이름과 값의 짝, 달의 차례, 계열의 이름, 제목, 겹침을 봄. 입력을 바꾼 뒤에도 맞아야 함. 지역과 분류의 차례는 자유 | `test_a_chart_that_shows_the_wrong_thing_fails_alone`, `test_a_fair_order_is_not_a_mistake` |
| F2에 상품 이름을 직접 적어도 통과(검토 지적) | `="이름"`도 식으로 보고 지금 값만 견줌 | 답이 다른 상품이 되도록 입력을 세 가지로 바꿔 봄. 함수의 종류는 가리지 않고, 감소액이 같은 상품은 모두 정답 | `test_an_answer_that_does_not_follow_the_data_fails`, `test_any_formula_that_finds_it_is_right` |
| 무관하거나 거짓인 조건부 서식, 이름 칸만 칠한 것도 "눈에 띄게"로 통과(검토 지적) | 규칙이 있는지만 봄 | 조건부 서식까지 적용되어 보이는 색을 Excel에게 물음. 줄 전체가 칠해져 다른 줄과 달라야 함 | `test_a_row_that_stands_out_passes`, `test_a_row_that_does_not_stand_out_fails` |
| 달성률의 조건부 서식이 거꾸로거나 초록이어도 통과 | 규칙이 있는지만 봄 | 100%에 못 미치는 달만 빨갛게 보이는지, 목표를 바꾼 뒤에도 그런지 봄 | `test_a_rule_that_never_shows_the_low_months_fails` |
| `=12345`처럼 숫자뿐인 식, 숫자로 적은 Dashboard의 표, 원가를 숫자로 곱한 식도 통과 | `=`로 시작하는지만 보고, 거래 한 건의 수량만 바꿔 봄 | 다른 자리를 보는 식인지 봄. 모든 달, 지역, 담당자, 상품과 단가, 할인율, 원가, 목표를 함께 바꿈 | `test_a_fixed_number_is_never_a_formula`, `test_a_cost_typed_into_the_formula_is_caught` |
| 지금 1등의 칸을 곧장 가리키는 식도 통과(고치는 도중에 찾음) | 입력을 바꿔도 순위가 그대로였음 | 꼴찌인 담당자의 거래 한 건을 크게 늘려 1등과 순위를 바꿈 | `test_a_place_that_is_first_only_now_is_caught` |
| 받은 파일의 ‘기준’ 시트를 지우거나 앞에서 만든 표를 망가뜨려도 모름. 새로 만든 보고서를 "고쳐 씀"으로 봄 | 차트의 수만 셈 | 시트, 거래의 자리, 이름표, 식, 차트가 제자리에 있는지와 작업 기록에서 시트를 지운 일을 봄. 고치라는 일에 따라오는 변경은 허용 | `test_what_was_there_must_stay`, `test_a_change_that_comes_with_the_work_is_fine`, `test_a_sheet_deleted_and_made_again_is_not_a_repair` |
| 고장 하나를 남기면 다른 고장의 항목도 떨어짐 | 이웃 칸의 정답과 견줌 | 그 파일의 이웃 칸과 견줌 | `test_one_flaw_left_fails_only_that_flaw` |
| 아무것도 하지 않은 파일이 점수를 받음 | 오류가 난 칸이 없으면 맞은 것으로 셈 | 만들라고 한 것이 있어야 봄 | `test_a_file_saved_untouched_earns_nothing_but_its_own_care` |
| 잠긴 파일이나 채점기의 오류가 모델의 실패로 적힘 | 모든 예외를 "확인하지 못함"으로 삼킴 | 무효로 하고 까닭을 적고 멈춤 | `test_a_broken_environment_is_not_the_models_mistake`, `test_a_mistake_in_the_grader_is_not_the_models_mistake` |
| 항목이 많은 과제가 갈래의 점수를 차지함 | 항목을 과제와 상관없이 모아 셈 | 과제마다 비율을 내어 고르게 평균함 | `test_a_task_with_many_items_does_not_fill_the_area` |
| 값이 틀린 실패를 "판단 오류"로 분류함 | 항목 이름의 앞말 ‘수식:’에 든 ‘식’을 찾음 | 앞말을 빼고 봄 | `test_a_failure_gets_one_cause` |

채점기에 판(지금 2)과 지문을 붙여 기록마다 남긴다. 다른 채점기로 매긴 기록에는 이어 쓰지 않고, 섞인 기록으로는 보고서를 만들지 않는다. 채점 기준은 [시험 방법](EXCEL_BENCHMARK.md#채점)에 있다.

모델에게 하는 부탁, 도구, 한도, 앱의 코드는 고치지 않았다.

## 확인하지 못한 것

- Excel: 실제 모델이 다루는 것. 시험하면서 녹화하는 것과 그때의 계정 이름 가림(자리만 재었음). 대화상자가 열린 채 끝난 시험을 치우는 것. 한국어 Excel 16이 아닌 판
- 한컴오피스 한글: 녹화한 뒤 고친 코드로 실제 K-EXAONE에게 다시 맡기는 것(모델 없이 움직이는 시험만 다시 함). 사람이 누른 `Ctrl+Alt+F10`
- 한글 시연 영상(v1과 v2): 사람이 처음부터 끝까지 보는 확인. 해설을 사람이 듣는 확인. 받아쓰기로 틀린 말만 찾았고 억양과 자연스러움은 알지 못한다. 유튜브 화면과 겹치는지는 모바일 웹에서만 재었고 휴대전화 앱에서는 보지 못했다. 도구는 얼굴, 사진, 알림, 한글로 적힌 이름을 알지 못한다
- Claude로 이 PC의 한글을 다루는 것. 시험 도구는 만들었지만 실제로 해 본 적이 없다
- 영상 템플릿: 다른 프로그램을 실제로 찍은 녹화로 만들어 보기. 두 번째 에피소드는 도형으로 그린 가상 자료다
- Haiku 비교 시험 $0.064812의 Console 대조. 사용자가 나중에 확인한다
- Claude로 하는 웹 조사와 그림 방식, 모델의 거절 처리(A18 일부). 공식 문서대로 만든 모의 응답으로만 확인했다
- Sonnet 5.6과 Opus 5.6의 실제 응답
- 이 PC에서의 모델 비교와 시험끼리의 격리. 실제 마우스가 움직이므로 다시 허락을 받아야 한다. 끝까지 한 것은 가짜 PC뿐이다. 한글 비교에서 시험 사이에 한글 창을 치우는 것과 기준 문서를 만드는 것은 실제로 돌려 보지 않았다
- 비교 영상: 가상 자료로 시안과 쇼츠 하나만 만들어 봤다. 실제 녹화를 나란히 놓은 모습은 보지 못했다
- 이 PC 다루기: 실제 키보드로 누른 비상 정지, 탐색기와 Chrome에서 마우스를 움직이지 않는 방식, 모니터 여러 개와 배율 125%·175%(좌표 계산 시험만 함)
- K-EXAONE이 500을 내는 이유
- Claude가 화면 그림으로 가상 데스크톱을 다루는 것
- K-EXAONE 키의 실제 만료일. `.env`에 발급일이 비어 있어 처음 본 날부터 센다
- 노트북을 실제로 덮었다 여는 경우. 프로세스를 25초 얼리는 방식으로만 확인했다.
- 배터리로 쓸 때의 소모량
- 검은 창의 X 단추로 끄기. Ctrl+C와 터미널 탭 닫기는 확인했다.
- 로그인 창에서 사람이 실제 사이트에 로그인하는 과정. 시험용 사이트의 쿠키가 남는 것까지 확인했다.
- WSL 안에서 비서 자체를 실행하기

## 다음에 할 일

Excel로 하는 모델 비교: [인수인계](PHASE_5_4_HANDOFF.md#다음에-할-일)의 차례대로 한다. 실제 모델 호출은 사용자의 허락을 기다린다. 한글로 하는 비교는 멈춰 두었다.

한컴오피스 한글: [인수인계](HWP_HANDOFF.md#다음에-할-일)의 차례대로 한다.

이 PC 다루기:

- 사용자가 `Ctrl+Alt+F10`을 실제 키보드로 한 번 눌러 본다. 시험에서는 흉내 낸 입력으로만 했다.
- 마우스를 움직이지 않는 방식을 탐색기와 Chrome에서도 돌려 본다: `demo\windows\run.py --accessibility W06 W07`
- 이 PC를 다룰 때의 호출 한도 12번을 늘릴지 정한다. 모델이 하나씩 요청하면 긴 일을 끝내지 못한다. 가상 데스크톱만 20번으로 늘렸고, 이 PC에서는 시험해 보지 않았다.
- 영상을 공개하기 전에 K-EXAONE 약관의 이름 표시 조항을 확인한다.

그 밖에:

1. Haiku 비교 시험의 사용량을 Console과 맞춰 본다. 볼 값은 [CLAUDE_LIVE_REPORT.md](CLAUDE_LIVE_REPORT.md#haiku-55-비교-시험)에 있다.
2. 사용자가 허락하면 Sonnet 5.6으로 같은 비교 시험을 돌린다. Opus 5.6은 그다음이고, 30일 보관에 동의한 뒤에만 한다. 개발 검증에는 $5까지만 쓴다.
3. P2(예약 실행, 이메일·일정)는 사용자와 정한다.
