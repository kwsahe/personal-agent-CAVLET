# Claude 5.6으로 옮기기

2026-12-21에 나온 Claude Sonnet 5.6과 Opus 5.6을 더하면서 바꾼 것을 적는다. 기준은 2026-12-22에 읽은 공식 문서다.

> **실제로 부른 것은 Haiku 5.5 한 번뿐이다(2026-12-23, [결과](CLAUDE_LIVE_REPORT.md#a02의-결과)).** 아래 "확인"은 SDK에 가짜 HTTP 응답을 넣은 시험이다. Sonnet 5.6과 Opus 5.6의 실제 응답과 Console의 청구액은 검증 대기다.

## 등록한 모델

| 모델 | ID | 쓰임 | 이 앱에서 |
|---|---|---|---|
| Claude Haiku 5.5 | `claude-haiku-5-5` | 정보 추출, 되풀이되는 간단한 일 | 직접 고를 때 |
| Claude Sonnet 5.6 | `claude-sonnet-5-6` | 여러 단계의 일, 화면 다루기 | 직접 고를 때 |
| Claude Opus 5.6 | `claude-opus-5-6` | 어려운 계획, 마지막 확인 | 직접 고르고 30일 보관에 동의했을 때 |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | 예전 설정 | 이미 설정에 적어 둔 경우만. 비교 시험에서는 뺀다 |

기능과 쓰임은 [models.py](../backend/app/providers/models.py), 단가는 [pricing.py](../backend/app/budget/pricing.py) 한 곳에만 적는다.

## 단가 (100만 토큰, 달러)

| 모델 | 입력 | 5분 캐시 쓰기 | 1시간 캐시 쓰기 | 캐시 읽기 | 출력 |
|---|---|---|---|---|---|
| Haiku 5.5 (프롬프트 10만 토큰까지) | 0.10 | 0.125 | 0.20 | 0.01 | 0.50 |
| Haiku 5.5 (10만 토큰 초과) | 0.50 | 0.625 | 1.00 | 0.05 | 2.50 |
| Sonnet 5.6 | 2.00 | 2.50 | 4.00 | 0.10 | 10.00 |
| Opus 5.6 | 4.00 | 5.00 | 8.00 | 0.20 | 20.00 |

장부는 정수 micro-USD로 적는다. 10만 토큰 기준에는 캐시에서 읽은 토큰도 넣는다. 생각 토큰은 출력에, 그림 토큰은 입력에 이미 들어 있어 따로 더하지 않는다. 모르는 과금 항목이 응답에 있으면 계산하지 않고 미정산으로 남긴다. 그 답은 쓰지 않고, 확인할 때까지 유료 호출을 막는다.

## 5.6에서 달라진 것과 한 일

| 달라진 것 | 한 일 | 확인 |
|---|---|---|
| 생각을 끌 수 없다. `disabled`와 `budget_tokens`를 보내면 400 | `thinking`을 보내지 않고 `output_config.effort`로만 조절한다 | `test_request_has_only_fields_the_model_accepts` |
| 사고 수준의 기본이 `medium` | 모델 표에 `medium`이라고 적어 항상 직접 보낸다. 작업마다 낮음·보통·높음을 고를 수 있다 | `test_task_effort_reaches_the_model_and_is_recorded` |
| `temperature`, `top_p`, 강제 `tool_choice`, 답 미리 채우기는 400 | 처음부터 보내지 않았다. 앞으로도 못 보내게 시험으로 막았다 | 위와 같은 시험 |
| 형식을 강제한 답이 `schema_enforcement_failed`로 끝날 수 있다. HTTP 200이고 요금이 나온다 | 그 답의 도구 호출은 하나도 실행하지 않고 버린 뒤 다시 묻는다. 되풀이되면 멈추고 알린다. 비용은 장부에 남는다 | `test_schema_failure_is_thrown_away_and_asked_again`, `test_repeated_schema_failure_stops_for_the_user` |
| JSON Schema에 없는 낱말(`nullable` 등)은 400 | 모든 도구의 입력 모양에서 표준 낱말만 쓰는지 검사한다 | `test_every_tool_schema_is_plain_json_schema` |
| 생각 블록이 모델, 계정, 대화에 묶인다. 지난 이력을 고치면 400 | 생각 블록을 받은 그대로 돌려보내고 이력은 뒤에 덧붙이기만 한다. 그래도 거절되면 생각 블록만 빼고 한 번 다시 보낸다. 토큰을 미리 셀 때 거절돼도 같다 | `test_answer_is_read_by_block_type_and_thinking_is_kept_as_is`, `test_rejected_history_is_sent_again_without_old_thoughts`, `test_counting_tokens_reports_a_rejected_history_the_same_way` |
| 예전 화면 도구 `computer_20251124`는 400 | 이미 `computer_toolset_20260801`을 쓰고 있었다 | `test_vision.py` |
| 새 블록과 종료 사유가 생길 수 있다 | 종류를 보고 읽는다. 모르는 블록은 건너뛰고 로그에 종류만 남긴다. 모르는 종료 사유면 도구를 실행하지 않는다 | `test_unknown_blocks_and_stop_reasons_do_not_break_reading`, `test_tools_run_only_when_the_model_stopped_to_use_them` |
| 답이 흐르는 중간에 오류가 올 수 있다 | 이미 요금이 생겼을 수 있으므로 "비용 모름"으로 남긴다. 들지 않았다고 치지 않는다 | `test_errors_never_claim_a_started_answer_was_free` |
| 안전 정책 거절(`refusal`) | 거기서 끝낸다. 다른 모델에게 넘기지 않으므로 서버의 `fallbacks`를 쓰지 않는다 | `test_refusal_is_final_and_runs_nothing` |
| 생각이 길어 출력 한도에서 잘릴 수 있다 | 잘린 뒤에만 다음 한 번의 한도를 8,192토큰으로 늘린다 | `test_output_room_grows_only_after_an_answer_was_cut` |
| Opus 5.6은 주고받은 내용을 30일 보관한다 | 유료 허락과 별개로 동의를 받는다. 동의가 없으면 예산을 예약하기 전에 막는다 | `test_phase5.py` |

위에서 파일 이름을 적지 않은 시험은 [test_claude.py](../backend/tests/test_claude.py)에 있다.

생각의 내용은 화면에도 로그에도 남기지 않는다. 화면에는 "요청 분석 중", "화면 확인 중", "작업 실행 중", "결과 검증 중", "서버 응답 대기 중", "사용자 승인 대기 중"만 나온다.

## SDK

`anthropic 2.21.0`을 그대로 둔다. 5.6 모델 ID, `schema_enforcement_failed`, 처음 보는 블록, 흐르는 중간의 오류를 넣어 보니 모두 읽을 수 있었다. SDK의 타입 목록에는 새 값이 없지만 값은 그대로 들어온다. 새 판에 꼭 필요한 기능이 생기면 그때 올린다.

SDK의 자동 재시도는 꺼 두었다(`max_retries=0`). 켜 두면 예산을 예약하지 않은 요청이 나갈 수 있다.

## 프롬프트 캐시

여러 번 이어지는 작업에서만 켠다. 화면 도구의 정의만 약 4,500토큰이라 두 번째 호출부터 캐시에서 읽으면 싸다. 예약할 때는 입력 전체를 캐시 쓰기 단가로 잡아 실제보다 적게 잡히지 않게 한다. `.env`의 `PROMPT_CACHE=false`로 끌 수 있다.

## 지시서와 다르게 한 것

- **Opus의 "승격".** 전에는 점검에 떨어지면 더 비싼 모델로 올렸다. 지시서가 자동 유료 전환을 금지하므로 없앴다([ADR 0008](adr/0008-여러-모델.md)).
- **5.5 대비 향상.** 공식 자료의 향상률은 여기 적지 않는다. 이 앱에서 잰 값이 아니다.

## 되돌리는 법

`.env`에서 `CLAUDE_MODEL_COMPLEX=claude-sonnet-5-5`로 적으면 예전 모델을 쓸 수 있다. DB의 새 칸은 비어 있어도 되므로 예전 기록은 그대로 읽힌다.
