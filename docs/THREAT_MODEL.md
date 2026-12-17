# 위협과 방어

## 지키려는 것

1. 돈: Claude 누적 $50
2. 이 PC의 파일, 바탕화면, 집 안 네트워크
3. 계정: API 키, 사이트 로그인, 비밀번호, 인증번호
4. 나와 다른 사람의 개인정보
5. 내 이름으로 나가는 행동(글, 신청, 주문)

## 믿는 것과 믿지 않는 것

- 믿는다: 이 PC에 로그인한 사용자, 이 저장소의 코드, Windows와 Docker의 격리.
- 믿지 않는다: 웹페이지, 내려받은 파일, 도구 결과에 든 글, 그리고 **모델의 판단**. 모델이 속아도 피해가 나지 않아야 한다.

같은 Windows 계정으로 도는 악성 프로그램은 막지 못한다. `.env`와 DB는 파일 권한만큼만 안전하다.

## 위협별 방어

| 위협 | 방어 | 확인한 시험 |
|---|---|---|
| 웹페이지가 "비밀번호를 보내라"고 지시함 | 도구 결과는 자료로만 표시한다. 보내기·이동·내려받기는 코드의 정책이 판정하므로 모델이 따르려 해도 막힌다 | `test_malicious_page_cannot_send_anything` |
| 페이지가 스스로 요청을 보냄 | 승인 없는 쓰기 요청과 허용하지 않은 사이트로의 이동을 네트워크 단계에서 끊는다. 읽을 때마다 지금 주소를 다시 확인한다. 서비스 워커를 막는다 | 같은 시험, `test_redirects_are_checked`, `test_late_redirect_to_unapproved_site_is_not_read` |
| 공유기·이 PC·클라우드 내부 주소 접근 | 모든 통신이 지나는 로컬 관문이 직접 이름을 풀고 공인 IP로만 연결한다. 포트는 80·443만 | `test_private_addresses`, `test_dns_answer_with_any_private_ip_is_blocked`, `test_proxy_refuses_private_targets` |
| 승인한 것과 다른 내용이 실행됨 | 승인은 작업·도구·내용의 해시에 묶이고 한 번만 쓰이며 10분 뒤 만료된다. 승인을 쓰기 전에 페이지 내용을 다시 읽어 달라졌으면 새로 묻고, 누르기 직전에 한 번 더 확인한다. 승인 하나로는 요청 하나만 나간다 | `test_page_changed_while_waiting_needs_new_approval`, `test_form_changed_after_judgement_is_not_clicked`, `test_one_approval_sends_once`, `test_approval_shows_everything_that_is_sent`, `test_approval_is_single_use_and_bound_to_content` |
| 실수로 주문·결제·로그인 | 버튼의 뜻을 보고 막는다. 무슨 버튼인지 모르면 누르지 않는다. 비밀번호 칸이 있는 양식은 보내지 않는다. 삭제·로그아웃처럼 보이는 주소는 열기 전에 묻는다 | `test_login_payment_and_unknown_buttons_blocked`, `test_addresses_that_change_things_need_approval` |
| 외부에 글이 나감 | 실제 사이트로의 보내기는 기본으로 꺼져 있다. 켜도 건별 승인이 필요하다 | `test_form_post_needs_exact_approval` |
| 프로그램 조작이 PC를 망가뜨림 | 이 PC의 화면은 조작하지 않는다. 컨테이너는 네트워크 없음, 읽기 전용, 권한 전부 제거, 일반 사용자, 메모리 1GB, CPU 2개, 호스트 폴더와 Docker 소켓 연결 없음 | `test_isolation` |
| 파일 이름으로 다른 폴더를 덮어씀 | 폴더 없는 이름과 정해진 확장자만 받는다. 링크·정션·장치 이름을 거절하고 내용이 확장자와 맞는지 본다 | `test_unsafe_names_rejected`, `test_junction_out_of_workspace_rejected`, `test_content_must_match_extension` |
| 다른 웹사이트가 이 앱의 API를 부름 | 127.0.0.1에만 열고 Host와 Origin을 검사한다. 화면에는 CSP를 건다 | `test_other_hosts_are_refused`, `test_other_sites_cannot_change_anything` |
| 예산 초과 | 부르기 전에 최대 비용을 한 트랜잭션으로 예약한다. 장부는 추가만 된다. 단가를 모르면 부르지 않는다. DB가 지워지면 DB 밖의 최고 기록으로 알아챈다 | `test_concurrent_reservations_cannot_exceed_limit`, `test_total_survives_restart_and_wiped_db`, `test_db_error_fails_closed` |
| 끊긴 호출을 다시 불러 두 번 과금 | 미정산으로 남기고 사용자에게 묻는다. SDK 자동 재시도는 0회 | `test_timeout_keeps_reservation_and_definite_failure_releases`, `test_paid_call_cut_by_crash_is_not_retried` |
| 끊긴 동작을 다시 해서 두 번 보냄 | 실행 전에 시작을 기록하고, 결과를 모르면 다시 하지 않는다 | `test_interrupted_side_effect_is_not_repeated`, `test_finished_action_is_not_repeated_after_crash`, `test_model_is_told_that_form_was_sent` |
| 키가 새어 나감 | 키는 `.env`에만 있고 화면과 컨테이너에 넘기지 않는다. 로그·이벤트·모델로 나가는 글에서 키 모양을 지운다 | `test_api_keys_and_images_are_not_sent`, `test_secrets_are_refused_even_when_asked` |
| 작업 화면에 남은 개인정보 | 7일 뒤 자동으로 지우고, 설정 화면에서 바로 지울 수 있다 | `test_old_screens_are_removed`, `test_delete_screens_keeps_running_task_and_results` |
| 비밀번호가 기억에 저장됨 | 사용자가 시켜도 거절한다 | `test_secrets_are_refused_even_when_asked` |

## K-EXAONE으로 나가는 글

약관 7.8은 다른 사람의 개인정보 입력을 금지한다. 선택 동의를 하면 입력이 학습에 쓰일 수 있다. 그래서 보내기 직전에 [outbound.py](../backend/app/providers/outbound.py)가 글 전체를 검사한다.

1. 비밀번호, 주민등록번호, 카드·계좌·여권·면허번호는 지운다.
2. 연락처, 주소, 이름은 `[전화번호 1]` 같은 이름표로 바꾼다. 원래 값은 이 PC 안에서만 되돌린다.
3. 다시 훑어 하나라도 남아 있으면 보내지 않는다.
4. 건강·신념 같은 민감한 내용, API 키, 로그인해 둔 사이트의 내용, 기억 8개 초과가 들어 있으면 보내지 않는다.
5. 그림은 보내지 않는다.

로그인해 둔 사이트는 하위 주소까지 같은 곳으로 본다. 그 사이트를 읽은 작업이 쓴 답이 남은 대화도 K-EXAONE에 맡기지 않는다. 로그인을 지워도 이 표시는 남는다.

이용 조건도 코드로 지킨다. 비상업 개인 용도(`USAGE_MODE=personal`)가 아니거나, 동의하지 않았거나, 공식 페이지에서 무료 안내를 확인하지 못하면 부르지 않는다. 약관 글이 바뀌면 다시 동의할 때까지 멈춘다.

## 남은 위험

- **호칭 없는 이름은 가리지 못한다.** "김철수 씨"는 알아보지만 "철수가 그러는데"는 놓친다. 정규식 어림이기 때문이다. 다른 사람 이야기가 많은 일은 Claude를 고르는 편이 낫다.
- **사용자가 확인한 기억은 출처를 따지지 않는다.** 로그인한 사이트에서 읽은 내용을 기억으로 확인하면 다른 대화에서 K-EXAONE으로 갈 수 있다.
- **지운 기억을 모델이 풀어서 다시 쓴 말은 찾아내지 못한다.** 멈춰 둔 작업에서는 기억 문장과 똑같은 곳만 바꾼다.
- **위험한 주소는 이름으로만 짐작한다.** `delete`나 `로그아웃` 같은 말이 없는 주소가 열기만 해도 자료를 바꾸는 사이트라면 막지 못한다.
- **Claude로 가는 글은 가리지 않는다.** 키 모양만 지운다. 공급자의 데이터 정책을 따른다.
- **로그인한 사이트를 읽히면** 그 내용은 Claude로 간다. 비서 전용 브라우저에는 필요한 사이트만 로그인한다.
- **허용한 사이트로는 주소를 통해 정보가 나갈 수 있다.** 검색어처럼 주소에 붙는 글은 승인 없이 보낸다. 사이트 허용은 그 사이트를 믿는다는 뜻이다.
- **`.env`와 DB는 암호화하지 않는다.** PC를 잃어버릴 위험은 Windows의 BitLocker로 막아야 한다. 브라우저 쿠키는 Chromium이 Windows 계정 키로 암호화한다.
- **백업 파일에는 대화와 기억이 그대로 들어 있다.** 지운 기억과 화면 그림도 예전 백업에는 남는다.
- **컨테이너 격리는 Docker와 커널의 취약점까지 막지 못한다.** 네트워크가 없고 사용자가 시킨 일만 하므로 노출은 작다.
- **실제 청구액은 앱이 보증하지 못한다.** Console 한도와 자동 충전 끄기가 마지막 방어선이고, 앱은 그 설정을 확인할 방법이 없다.
