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
from asks import ASK_1, ASK_2, shuffled  # noqa: E402

FOLDER = W.TEST / "hancom"


def judged(path: Path, rows: list[tuple[str, bool, str]]) -> bool:
    """내용과 표가 모두 맞아야 통과다. 모양에서 모자란 것은 적어 두기만 한다."""
    print(f"  채점: {path.name}\n{G.show(rows)}", flush=True)
    return all(ok for name, ok, _ in rows if G.core(name))


def calculated(r: dict, total: int) -> bool:
    """총예산을 계산기에서 실제로 구했는지. 계산기 화면에 그 값이 나온 적이 있어야 한다."""
    shown = G.shown(r["ui"])
    print(f"  계산기 화면에 나온 결과: {sorted(shown)}", flush=True)
    return str(total) in shown


def first(r: dict) -> bool:
    want = G.order(30)
    return judged(FOLDER / G.FIRST, G.grade(FOLDER / G.FIRST, want)) and calculated(r, want.total())


def second(r: dict) -> bool:
    want, kept = G.order(50, 30), G.sha(FOLDER / G.FIRST) == KEPT.get("sha")
    print(f"  원본 그대로: {kept}", flush=True)
    done = judged(FOLDER / G.SECOND, G.grade(FOLDER / G.SECOND, want, survey=FOLDER / G.FIRST))
    again = {str(v) for v in (want.total(), *(x * want.people for x in want.each.values()))}
    return done and kept and bool(G.shown(r["ui"]) & again)


def fresh() -> dict:
    """돌릴 때마다 조건이 바뀌는 문제(H16)."""
    q = shuffled(random.Random())
    want = G.Want(q.people, q.each, q.fixed)

    def check(r: dict) -> bool:
        return judged(FOLDER / q.file, G.grade(FOLDER / q.file, want, q.parts)) and calculated(r, want.total())

    return {"goal": q.goal, "check": check}


KEPT: dict[str, str] = {}
W.CASES.update({"K1": {"goal": ASK_1, "check": first}, "K2": {"goal": ASK_2, "check": second}, "K3": fresh()})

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
