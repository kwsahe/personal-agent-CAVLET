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
| 가상 데스크톱의 프로그램이 PC를 망가뜨림 | 컨테이너는 네트워크 없음, 읽기 전용, 권한 전부 제거, 일반 사용자, 메모리 1GB, CPU 2개, 호스트 폴더와 Docker 소켓 연결 없음 | `test_isolation` |
| 글로 다루는 가상 데스크톱에서 엉뚱한 것을 누름 | 모델은 요소 번호만 보낸다. 누르기 전에 그 번호가 무엇인지 컨테이너에 묻고 이름·창·종류로 판정한다. 명령 창, `/work` 밖 이동, 글이 아닌 파일 열기는 막고, 덮어쓰기와 삭제는 본문 지문에 묶어 승인받는다 | `test_press_policy`, `test_text_policy`, `test_key_policy`, `test_file_manager_reads_details_and_stays_inside` |
| 그림으로 다루는 가상 데스크톱에서 엉뚱한 것을 누름 | 모델은 좌표와 키만 보낸다. 누르기 직전에 그 자리를 읽어 위와 같은 규칙으로 판정하고, 화면이 그대로일 때만 누른다. 바탕화면과 작업 표시줄처럼 읽을 수 없는 자리는 막는다. 작업 표시줄에는 실행 단추와 설정 프로그램이 없다 | `test_click_policy`, `test_mouse_cannot_go_around_approval`, `test_taskbar_cannot_start_programs`, `test_file_dialog_cannot_delete` |
| 키보드로 승인을 피해 감 | 열린 메뉴에서 `s`를 누르면 저장이 되듯, 키는 무엇을 누르는지 이름으로 알 수 없다. 그래서 쓸 키만 적어 두고 나머지는 막는다. 메뉴가 열려 있으면 닫기와 이동만, 단추를 누르는 키는 한 번씩만 된다. 판정한 화면과 누를 때의 화면이 다르면 누르지 않는다 | `test_key_policy`, `test_keyboard_cannot_go_around_approval`, `test_file_manager_keys_reach_neither_commands_nor_hidden_files` |
| 판정한 것과 다른 것이 눌림 | 열린 메뉴나 다른 창에 가린 요소를 마우스로 누르면 위에 있는 항목이 눌린다. 메뉴를 닫고 그 창을 앞으로 가져온 뒤 누르며, 그래도 메뉴 항목에 가려 있으면 누르지 않는다 | `test_click_lands_on_the_judged_element_not_on_what_covers_it` |
| 떠 있는 알림을 건너뛰고 그 밑의 단추를 누름 | 접근성으로는 덮인 단추도 눌린다. 웹 화면에서는 그 자리 맨 위에 무엇이 있는지 물어, 덮였으면 목록에 적고 누르지 않는다 | `test_what_lies_under_a_popup_is_marked_and_not_pressed` |
| 가상 브라우저로 컨테이너의 다른 파일을 봄 | 브라우저 정책(`policies.json`)이 `/work` 밖의 주소를 모두 막는다. 링크와 `%2e%2e` 같은 우회 주소에도 통한다 | `test_browser_opens_only_files_in_the_work_folder` |
| 프로그램 화면의 비밀번호가 모델로 감 | 비밀번호 칸과 이름에 토큰·비밀번호가 든 칸은 컨테이너 안에서 값을 뺀다. 읽기와 쓰기도 거절한다 | `test_secret_fields_never_leave_the_container` |
| 파일 이름으로 다른 폴더를 덮어씀 | 폴더 없는 이름과 정해진 확장자만 받는다. 링크·정션·장치 이름을 거절하고 내용이 확장자와 맞는지 본다 | `test_unsafe_names_rejected`, `test_junction_out_of_workspace_rejected`, `test_content_must_match_extension` |
| 다른 웹사이트가 이 앱의 API를 부름 | 127.0.0.1에만 열고 Host와 Origin을 검사한다. 화면에는 CSP를 건다 | `test_other_hosts_are_refused`, `test_other_sites_cannot_change_anything` |
| 예산 초과 | 부르기 전에 최대 비용을 한 트랜잭션으로 예약한다. 장부는 추가만 된다. 단가를 모르면 부르지 않는다. DB가 지워지면 DB 밖의 최고 기록으로 알아챈다 | `test_concurrent_reservations_cannot_exceed_limit`, `test_total_survives_restart_and_wiped_db`, `test_db_error_fails_closed` |
| 시험이라고 속여 유료 호출을 내보냄 | 용도나 이름은 요청하는 쪽이 적는 값이라 승인으로 치지 않는다. 유료 시험은 첫 호출의 금액을 사용자가 Console과 맞춰 본 뒤에만 나가고 예외가 없다. 전에 있던 임시 허락은 [없앴다](adr/0011-haiku-임시-허락.md#폐기한-까닭) | `test_no_name_opens_the_door_before_the_bill_is_checked`, `test_the_trial_is_gone` |
| 요금을 모르는 채로 시험이 계속됨 | 미확정 요금이 하나라도 있으면 유료 시험을 모두 막는다. 사용자가 실제 금액을 적어야 풀린다 | `test_an_unknown_bill_stops_every_paid_test`, `test_a_call_cut_by_a_crash_stops_the_tests_too` |
| 시험 도구가 남의 작업을 취소하거나 두 번 과금함 | 실제 시험은 Windows 뮤텍스로 한 번에 하나만 돈다. 자기 기록에 있는 작업만 취소하고, 모르는 작업이 돌고 있으면 시작하지 않는다. 사용자가 취소한 시험은 저절로 다시 하지 않는다([ADR 0015](adr/0015-실제-시험은-한-번에-하나.md)) | `test_of_many_started_at_once_only_one_runs`, `test_only_what_a_dead_run_left_open_is_cancelled`, `test_nothing_starts_while_the_assistant_works_for_someone_else`, `test_a_test_the_user_cancelled_is_not_started_again_by_itself`, `test_a_task_made_without_an_answer_is_cancelled`, `test_a_paused_test_is_not_lost_when_the_first_request_fails` |
| 비교 시험에 사용자의 기억, 글, 로그인이 섞여 모델로 감 | 시험에는 기억을 넣지 않는다. 사용자의 일이 만든 파일도 넣지 않고, 사용자가 로그인해 둔 브라우저 프로필 대신 빈 프로필을 준다 | `test_tests_do_not_carry_the_users_memories`, `test_a_test_starts_without_anyone_elses_files`, `test_tests_never_open_the_users_signed_in_browser` |
| 비교 시험이 다른 시험의 답을 봄 | 독립 시험은 아무것도 물려받지 않는다. 이어 하는 시험은 서버가 확인한 앞 시험의 결과만 받는다. 그래도 섞이면 무효로 적고 멈춘다([ADR 0014](adr/0014-시험마다-자료를-나눈다.md)) | `test_a_mark_left_by_another_test_is_nowhere_in_the_new_desktop`, `test_only_a_finished_twin_can_be_followed`, `test_a_changed_state_is_not_picked_up_again`, `test_a_test_that_saw_other_files_is_void`, `test_another_runs_file_of_the_same_name_is_noticed`, `test_the_users_work_cannot_open_the_tests` |
| 끊긴 호출을 다시 불러 두 번 과금 | 미정산으로 남기고 사용자에게 묻는다. SDK 자동 재시도는 0회 | `test_timeout_keeps_reservation_and_definite_failure_releases`, `test_paid_call_cut_by_crash_is_not_retried` |
| 끊긴 동작을 다시 해서 두 번 보냄 | 실행 전에 시작을 기록하고, 결과를 모르면 다시 하지 않는다 | `test_interrupted_side_effect_is_not_repeated`, `test_finished_action_is_not_repeated_after_crash`, `test_model_is_told_that_form_was_sent` |
| 키가 새어 나감 | 키는 `.env`에만 있고 화면과 컨테이너에 넘기지 않는다. 로그·이벤트·모델로 나가는 글에서 키 모양을 지운다 | `test_api_keys_and_images_are_not_sent`, `test_secrets_are_refused_even_when_asked` |
| 작업 화면에 남은 개인정보 | 7일 뒤 자동으로 지우고, 설정 화면에서 바로 지울 수 있다 | `test_old_screens_are_removed`, `test_delete_screens_keeps_running_task_and_results` |
| 비밀번호가 기억에 저장됨 | 사용자가 시켜도 거절한다 | `test_secrets_are_refused_even_when_asked` |

## 이 PC를 직접 다룰 때

컨테이너의 벽이 없다. 잘못 누르면 실제 PC에서 일이 벌어지므로 할 수 있는 일을 가상 데스크톱보다 좁게 잡았다.

| 위협 | 방어 | 확인한 시험 |
|---|---|---|
| 켠 줄 모르는 사이에 움직임 | `.env`와 설정 화면에서 모두 켜야 하고 다시 시작하면 꺼진다. 켜져 있으면 왼쪽 칸에 늘 보인다. 연습 모드는 쓸 수 없고, 어느 AI 모델이든 같은 판정을 거친다 | `test_windows_control_is_off_until_the_user_turns_it_on`, `test_restarting_turns_windows_control_off`, `test_practice_mode_never_touches_this_pc`, `test_every_model_gets_the_same_view_tools_and_rules`, `test_practice_mode_never_touches_this_pc` |
| 멈출 수 없음 | `Ctrl+Alt+F10`은 모델의 답을 기다리는 동안에도 따로 도는 프로세스가 듣는다. 누른 키와 단추를 놓고 비상 정지를 건다. 등록하지 못하면 시작하지 않는다 | `test_the_hotkey_stops_the_whole_app`, `test_stop_during_a_click_still_lets_the_button_go`, `test_the_control_process_does_not_start_when_the_hotkey_is_taken` |
| 멈춘 것이 저절로 풀림 | 정지를 DB에 적지 못하면 적을 때까지 다시 적고 움직이지 않는다. 쉬던 작업, 다시 시작한 앱, 백업 되돌리기, 시험 도구 어느 것도 정지를 풀거나 하던 일을 잇지 못한다 | `test_a_stop_that_could_not_be_saved_still_holds`, `test_a_stop_heard_only_in_an_answer_stops_the_whole_app`, `test_a_started_task_does_not_go_on_by_itself_after_the_stop_is_released`, `test_restoring_does_not_release_the_emergency_stop`, `test_nobody_but_the_user_releases_the_emergency_stop` |
| 사용자와 마우스를 다툼 | 비서의 입력에는 표식을 붙인다. 표식이 없는 입력이 오면 바로 멈추고, 사용자가 이어서 하기를 눌러야 다시 움직인다 | `test_our_input_carries_a_mark_and_everything_else_is_the_user`, `test_mouse_stops_midway_when_the_user_grabs_it`, `test_touching_the_mouse_pauses_and_resumes` |
| 사용자의 창이나 파일을 읽고 고침 | 비서가 연 창만 다룬다. 이미 열려 있던 창은 허용한 프로그램이라도 목록에 나오지 않는다. 탐색기가 시험 폴더를 벗어나면 내용을 읽지 않는다 | `test_only_windows_the_assistant_opened_exist`, `test_programs_are_known_by_their_file_not_their_title` |
| 다른 폴더에 저장하거나 덮어씀 | 저장과 열기는 `workspace\windows-test` 안의 전체 경로만 받는다. 밖으로 나가는 연결 폴더도 거절한다. 있는 이름이면 막고, 비서가 만든 파일을 고칠 때는 승인을 받는다 | `test_saving_only_makes_new_files_inside_the_folder`, `test_a_link_out_of_the_folder_is_not_inside`, `test_an_existing_name_is_never_overwritten`, `test_changing_our_own_file_asks_first` |
| 가려진 단추 대신 위에 뜬 것을 누름 | 누르기 직전에 그 자리에서 클릭을 받을 창과 요소를 다시 확인한다 | `test_checks_the_element_again_right_before_acting`, `test_a_click_through_overlay_does_not_hide_the_window` |
| 비밀번호와 키가 모델로 감 | 비밀번호 칸과 비밀로 보이는 칸의 값은 제어 프로세스 안에서 뺀다. 제어 프로세스에는 API 키를 넘기지 않는다. 화면 그림은 모델에 보내지 않는다 | `test_secrets_never_leave_the_process`, `test_the_control_process_never_sees_the_keys` |
| 웹페이지가 시킨 일을 함 | 시험용 Chrome은 로그인하지 않은 프로필이고 접속 관문을 지난다. 허락하지 않은 사이트의 내용은 가린다 | `test_contents_of_an_unapproved_site_are_hidden` |
| 비교 시험이 사용자의 파일이나 다른 시험의 폴더와 창을 봄 | 시험마다 시험 폴더 안에 따로 폴더를 두고 그 밖은 모두 막는다. 폴더가 바뀌면 앞서 연 창을 비서의 창으로 치지 않는다. 사용자의 일에서도 시험들의 폴더는 밖이다 | `test_a_test_cannot_reach_out_of_its_folder`, `test_the_users_work_cannot_open_the_tests`, `test_windows_of_another_test_are_forgotten`, `test_a_same_name_in_another_test_does_not_make_it_ours` |
| 한글로 사용자의 문서를 읽거나 고침 | 비서가 켜지 않은 한글이 떠 있으면 시작하지 않는다. 시험 폴더의 `hancom` 밖의 문서는 이름도 내용도 읽지 않는다. 있는 이름에는 저장하지 않고, 비서가 만든 문서를 덮어쓸 때는 승인을 받는다 | `test_documents_stay_in_their_own_folder`, `test_a_changed_copy_keeps_the_first_file`, `test_saving_over_our_own_document_asks_first` |
| 한글의 대화상자에서 뜻하지 않은 것을 누름 | 취소, 닫기, 하나뿐인 확인만 누를 수 있다. 대화상자가 떠 있으면 문서에 쓰지 않는다. 키는 Escape만 받는다 | `test_only_harmless_buttons_of_hancom_can_be_pressed`, `test_keys_do_not_reach_the_document` |
| Excel로 사용자의 문서를 읽거나 고침 | 한글과 같은 코드가 막는다. 비서가 켜지 않은 Excel이 떠 있으면 시작하지 않고, 시험 폴더의 `excel` 밖의 문서는 읽지 않는다. 최근 문서가 보이는 시작 화면은 띄우지 않고 풍선 도움말은 읽지 않는다 | `test_excel_host.py`, `test_excel.py` |
| 식으로 자료를 밖에 보내거나 다른 프로그램을 부름 | 인터넷, 다른 파일, 다른 프로그램을 부르는 식은 치기 전에 거절한다. 매크로가 든 파일은 다루지 않는다 | `test_excel.py` |
| 시연 영상으로 개인정보가 새어 나감 | 화면의 정한 자리만 찍고 배경은 막으로 덮는다. 모르는 창이 찍힌 촬영은 쓰지 않는다. 폴더 목록과 시작 화면은 가리고, 모든 프레임에서 가린 것이 비치는지 견준 뒤에만 영상을 만든다. 만든 영상은 이 PC 안의 글자 인식으로 다시 읽는다. 원본과 영상은 Git에 올리지 않는다 | `test_a_folder_list_is_never_seen_while_its_window_arrives`, `test_a_window_behind_never_opens_a_hole_in_the_one_in_front`, `test_a_take_with_an_unknown_window_is_refused` |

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

- **가상 데스크톱 화면의 글은 K-EXAONE으로 나간다.** 글로 다루는 방식에서는 지금 창의 글 앞부분이, 모델이 본문 읽기를 부탁하면 그 본문이 나간다. 위의 전송 검사를 똑같이 거친다. 로그인한 사이트를 읽은 작업의 파일은 가상 데스크톱에 넣지 않는다.
- **가상 데스크톱의 위험 판정은 프로그램에 적힌 이름에 기댄다.** 영어 화면의 Save, Replace, Remove 같은 이름을 본다. 프로그램을 바꾸면 규칙을 다시 확인해야 한다.
- **이 PC를 다룰 때는 격리가 없다.** 판정이 틀리면 실제 PC에서 일이 벌어진다. 판정은 한국어 Windows 11의 단추 이름에 기댄다. 프로그램이 바뀌어 이름이 달라지면 대개 막히지만, 규칙을 다시 확인해야 한다.
- **한글이 저장한 파일에는 Windows 계정 이름이 들어 있다.** 모델에는 보내지 않지만 파일을 남에게 주면 함께 간다. 주기 전에 문서 정보에서 지워야 한다.
- **Excel이 저장한 파일에는 만든 사람의 이름이 들어 있다.** 한글과 같다. 남에게 주기 전에 문서 검사로 지워야 한다.
- **Excel에서 붙여넣기는 클립보드를 쓴다.** 사용자가 복사해 둔 것이 사라진다. 시험 전에 알린다.
- **시연 영상의 개인정보 검사는 아는 것만 찾는다.** 사용자의 한글 이름, 사진, Windows 알림은 자동으로 찾지 못한다. 공개하기 전에 사람이 끝까지 봐야 한다.
- **이 PC에서는 비교 시험끼리 완전히 나누지 못한다.** 폴더, 비서가 다루는 창, 브라우저 프로필은 나눴다. 앞 시험의 창이 화면에 남는 것과 메모장·계산기의 설정이 이어지는 것은 막지 못한다. 모델이 읽을 길은 막았지만 창이 가려 시험이 실패할 수는 있다.
- **비서가 연 창의 글은 K-EXAONE으로 나간다.** 메모장을 켜면 지난번에 저장하지 않은 글이 함께 뜰 수 있다. 그런 창은 비서의 창으로 치지 않아 읽지 않고, 빈 창을 하나 더 열어 그 창만 다룬다.
- **호칭도 이름표도 없이 처음 나온 이름은 가리지 못한다.** "김철수 씨"나 "김철수에게"는 알아보고 그 뒤로는 "김철수"만 나와도 가리지만, 처음부터 "철수가 그러는데"라고 하면 놓친다. 정규식 어림이기 때문이다. 두 모델 모두 그렇다.
- **사용자가 확인한 기억은 출처를 따지지 않는다.** 로그인한 사이트에서 읽은 내용을 기억으로 확인하면 다른 대화에서 K-EXAONE으로 갈 수 있다.
- **지운 기억을 모델이 풀어서 다시 쓴 말은 찾아내지 못한다.** 멈춰 둔 작업에서는 기억 문장과 똑같은 곳만 바꾼다.
- **위험한 주소는 이름으로만 짐작한다.** `delete`나 `로그아웃` 같은 말이 없는 주소가 열기만 해도 자료를 바꾸는 사이트라면 막지 못한다.
- **Claude에는 K-EXAONE보다 많은 내용이 갈 수 있다.** 연락처·주소·이름을 이름표로 바꾸고 비밀번호·주민등록번호·카드번호를 지우는 것은 두 모델이 같다. 가리지 못했거나 API 키가 들어 있으면 보내지 않는 것도 같다. 다만 건강·신념 같은 내용과 로그인한 사이트의 글을 통째로 막는 검사는 K-EXAONE 약관 때문에 둔 것이라 Claude에는 하지 않는다.
- **Opus 5.6에 보낸 내용은 Anthropic이 30일 보관한다.** 따로 동의해야 쓸 수 있다.
- **그림 속 글자는 가리지 못한다.** 화면 그림을 보낼 때 개인정보 줄은 검게 칠하지만, 사진이나 캔버스에 그려진 글자는 접근성 정보에 없어 알아보지 못한다. 그래서 그림은 가상 데스크톱과 비서 전용 브라우저의 것만 보내고 이 PC의 것은 보내지 않는다. 브라우저의 그림은 본문, 입력칸, 안쪽 틀의 글에 개인정보가 있으면 아예 보내지 않는다.
- **로그인한 사이트를 읽히면** 그 내용은 Claude로 간다. 비서 전용 브라우저에는 필요한 사이트만 로그인한다.
- **허용한 사이트로는 주소를 통해 정보가 나갈 수 있다.** 검색어처럼 주소에 붙는 글은 승인 없이 보낸다. 사이트 허용은 그 사이트를 믿는다는 뜻이다.
- **`.env`와 DB는 암호화하지 않는다.** PC를 잃어버릴 위험은 Windows의 BitLocker로 막아야 한다. 브라우저 쿠키는 Chromium이 Windows 계정 키로 암호화한다.
- **백업 파일에는 대화와 기억이 그대로 들어 있다.** 지운 기억과 화면 그림도 예전 백업에는 남는다.
- **컨테이너 격리는 Docker와 커널의 취약점까지 막지 못한다.** 네트워크가 없고 사용자가 시킨 일만 하므로 노출은 작다.
- **실제 청구액은 앱이 보증하지 못한다.** Console 한도와 자동 충전 끄기가 마지막 방어선이고, 앱은 그 설정을 확인할 방법이 없다.
