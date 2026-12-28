# ruff: noqa: E501, S311 (문구는 한 줄로 둔다. 무작위 값은 시험 문제일 뿐이다)
"""실제 K-EXAONE 에게 한글 문서를 맡겨 본다. 녹화하지 않는다.
사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\trial.py K1 K2 K3 [--fresh]

**실제 마우스와 키보드가 움직인다. PC 앞의 사람이 허락했을 때만 돌린다.** 시험용 비서, 승인, 기록은 demo/windows/run.py 의
것을 그대로 쓴다. K1 과 K2 는 지시서의 사용자 명령 1과 2, K3 은 돌릴 때마다 행사와 인원과 값이 바뀌는 문제다(H16).
"""

import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "windows")]
import grade as G  # noqa: E402, N812
import run as W  # noqa: E402, N812

FOLDER = W.TEST / "hancom"
ASK_1 = """다음 달에 30명을 대상으로 AI 활용 교육을 진행하려고 해.

강사비는 30만원,
강의실 대관료는 15만원,
교재비는 1인당 5천원,
다과비는 1인당 3천원이야.

계산기를 이용해서 총예산을 계산하고,
한컴오피스 한글을 직접 열어서
AI 활용 교육 행사 기획안을 작성해줘.

행사 목적, 교육 대상, 주요 교육 내용,
세부 운영 예산, 기대 효과를 포함해줘.

예산은 표로 정리하고,
제목은 크게 가운데 정렬해서
실제 업무용 문서처럼 만들어줘.

AI교육_행사기획안.hwpx라는 이름으로
테스트 폴더에 저장해줘."""
ASK_2 = """교육 인원이 30명에서 50명으로 변경됐어.

계산기를 이용해서 교재비와 다과비를 다시 계산하고,
기존 한글 기획안을 열어서 인원과 예산 표,
총예산을 수정해줘.

마지막에는 교육 이후 만족도 조사 계획도 추가해줘.

기존 파일은 보존하고
AI교육_행사기획안_수정본.hwpx로 저장해줘."""
MUST = (
    "파일",
    "내용:",
    "표: 실제",
    "표: 강사",
    "표: 대관",
    "표: 교재",
    "표: 다과",
    "표: 합계",
    "표: 재료",
    "표: 간식",
    "표: 진행",
    "표: 장소",
)


def judged(path: Path, rows: list[tuple[str, bool, str]]) -> bool:
    """내용과 표가 모두 맞아야 통과다. 모양에서 모자란 것은 적어 두기만 한다."""
    print(f"  채점: {path.name}\n{G.show(rows)}", flush=True)
    return all(ok for name, ok, _ in rows if name.startswith(MUST))


def calculated(r: dict, total: int) -> bool:
    """총예산을 계산기에서 실제로 구했는지. 계산기 화면에 그 값이 나온 적이 있어야 한다."""
    shown = {W.digits(str(e.get("display"))) for e in r["ui"]}
    print(f"  계산기 화면에 나온 결과: {sorted(shown - {'None'})}", flush=True)
    return str(total) in shown


def first(r: dict) -> bool:
    want = G.order(30)
    return judged(FOLDER / G.FIRST, G.grade(FOLDER / G.FIRST, want)) and calculated(r, want.total())


def second(r: dict) -> bool:
    want, kept = G.order(50, 30), G.sha(FOLDER / G.FIRST) == KEPT.get("sha")
    print(f"  원본 그대로: {kept}", flush=True)
    done = judged(FOLDER / G.SECOND, G.grade(FOLDER / G.SECOND, want, survey=FOLDER / G.FIRST))
    return (
        done
        and kept
        and any(
            str(v) in W.digits(str(e.get("display"))) for e in r["ui"] for v in want.each.values() for v in (v * 50,)
        )
    )


def shuffled() -> dict:
    event = random.choice(["사내 요리 교실", "가족 천문 관측회", "마을 목공 체험", "신입 등산 모임"])
    n, a, b = random.randint(12, 48), random.randint(3, 19) * 500, random.randint(2, 9) * 500
    fee, room = random.randint(11, 39) * 10_000, random.randint(5, 24) * 10_000
    name = f"{event.replace(' ', '')}_{random.randint(100, 999)}.hwpx"
    want = G.Want(n, {"재료": a, "간식": b}, {"진행": fee, "장소": room})
    goal = (
        f"{event}를 {n}명으로 열려고 해. 진행비는 {fee:,}원, 장소 대여비는 {room:,}원이고 재료비는 한 사람에 {a:,}원, "
        f"간식비는 한 사람에 {b:,}원이야. 계산기로 총예산을 구하고 한글로 행사 계획서를 써줘. 목적, 대상, 진행 내용, 예산을 넣고 "
        f"예산은 표로 정리해줘. {name}로 저장해줘."
    )
    parts = {k: G.PARTS[k] for k in ("목적", "대상", "예산")}

    def check(r: dict) -> bool:
        return judged(FOLDER / name, G.grade(FOLDER / name, want, parts)) and calculated(r, want.total())

    return {"goal": goal, "check": check}


KEPT: dict[str, str] = {}
W.CASES.update({"K1": {"goal": ASK_1, "check": first}, "K2": {"goal": ASK_2, "check": second}, "K3": shuffled()})

STOPPED = ("USER_INPUT", "USER_BUSY", "EMERGENCY_STOP")


def main(argv: list[str]) -> None:
    """요청마다 비서를 새로 켜고 끝나면 창을 닫는다. 앞 시험의 문서가 남으면 다음 시험이 그것을 읽는다."""
    flags = [a for a in argv if a.startswith("--")]
    for key in (a for a in argv if not a.startswith("--")):
        KEPT["sha"] = G.sha(FOLDER / G.FIRST) if (FOLDER / G.FIRST).exists() else ""
        log = W.LOGS / "server.log"
        since = log.stat().st_size if log.exists() else 0
        rows = W.main([key, *flags])
        flags = []  # 폴더를 비우거나 비상 정지를 푸는 것은 처음 한 번만 부탁받은 일이다
        if not rows or rows[-1]["code"] in STOPPED:
            print("사용자가 멈췄으므로 남은 시험을 돌리지 않습니다. 열린 한글도 그대로 둡니다.")
            return
        time.sleep(2)
        if left := {str(h): app for h, app in W.opened(since) if app == "hancom"}:
            import drive  # noqa: PLC0415 (한글이 남았을 때만 쓴다)

            drive.discard(left)


if __name__ == "__main__":
    main(sys.argv[1:])
