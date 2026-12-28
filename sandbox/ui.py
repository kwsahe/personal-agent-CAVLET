#!/usr/bin/python3
"""가상 데스크톱 안에서 AT-SPI 로 화면 구조를 읽고 요소를 조작한다.

표준 입력으로 요청 JSON 하나를 받고 표준 출력으로 답 JSON 하나를 쓴다. 명령을 실행하는 기능은 없다.
화면 그림 방식도 누르기 직전에 이 파일로 그 자리에 무엇이 있는지 확인한다(look 의 at, xdo).
무엇을 허락할지는 컨테이너 밖의 backend/app/tools/desktop.py 가 정한다. 여기서는 사실만 알려 주고,
화면과 맞지 않는 요청(사라진 요소, 꺼진 단추, 다른 대화상자가 막은 창)은 거절한다.

요소 번호는 s<화면 번호>-<순서> 모양이다. 화면이 바뀌면 이전 번호는 쓸 수 없다.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import warnings

warnings.simplefilter("ignore")
import gi  # noqa: E402

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

S = Atspi.StateType
STORE = "/tmp/ui-snapshots.json"
KEEP = 20  # 기억해 두는 화면 수
MAX_KIDS = 400
MAX_TEXT = 200_000
PREVIEW = 160  # 목록에 보여 줄 글 길이. 전체는 read 로 읽는다.
FRAME = 80  # 창 테두리와 제목 표시줄 때문에 X 창과 접근성 창의 상자가 다를 수 있는 정도(실측 48)
MAX_PATH = 4096  # 이보다 긴 경로는 운영체제가 열지 않는다

WINDOWS = {"frame", "dialog", "alert", "file chooser", "color chooser", "font chooser", "window"}
MENU_ITEMS = {"menu item", "check menu item", "radio menu item"}
TABLES = {"table", "tree table", "tree"}
TEXTS = {"text", "entry", "editbar", "password text", "spin button", "terminal"}
PLAIN = {"label", "heading", "paragraph", "status bar", "static", "alert", "caption", "notification"}
LEAF = {"button", "push button", "toggle button", "check box", "radio button", "link", "slider", "progress bar"}
CHOICES = TABLES | {"combo box", "list", "list box", "list item", "row", "page tab"}
PREFER = ("click", "press", "activate", "toggle", "open", "jump", "select")
SECRET = re.compile(
    r"passw|passcode|passphrase|\botp\b|\bpin\b|token|secret|api.?key|비밀\s*번호|암호|인증\s*(번호|코드)|토큰|보안\s*코드",
    re.I,
)


class Fail(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


# ── 읽기 ─────────────────────────────────────────────────────


def steady(read, *a):
    """읽는 사이 요소가 사라졌으면 처음부터 다시 읽는다. 누르거나 쓰는 일에는 쓰지 않는다.

    요소를 하나씩 물어 읽으므로, 창이 열리고 닫히는 사이에 읽으면 도중에 하나가 없어지곤 한다.
    정말로 답하지 않는 프로그램은 한 번 묻는 데 3초가 걸리므로 되풀이하지 않고 알리게 된다.
    """
    end = time.time() + 3
    while True:
        try:
            return read(*a)
        except GLib.Error:
            if time.time() > end:
                raise
            time.sleep(0.1)


def kids(o):
    for i in range(min(o.get_child_count(), MAX_KIDS)):
        try:
            c = o.get_child_at_index(i)
        except GLib.Error:
            continue
        if c is not None:
            yield c


def walk(o):
    yield o
    for c in kids(o):
        yield from walk(c)


def has(o, *states):
    st = o.get_state_set()
    return all(st.contains(s) for s in states)


def squash(text):
    return " ".join((text or "").replace("￼", " ").split())


def related(o, kind):
    for r in o.get_relation_set() or []:
        if r.get_relation_type() == kind and r.get_n_targets():
            return r.get_target(0)
    return None


def label_of(o):
    by = related(o, Atspi.RelationType.LABELLED_BY)
    return squash(by.get_name()).rstrip(":") if by else ""


def name_of(o):
    """이름. 없으면 붙어 있는 이름표, 설명 순으로 찾는다."""
    return squash(o.get_name()) or label_of(o) or squash(o.get_description())


def text_of(o, start=0, size=MAX_TEXT):
    t = o.get_text_iface()
    if t is None:
        return ""
    end = min(Atspi.Text.get_character_count(t), start + size)
    return Atspi.Text.get_text(t, start, end) if end > start else ""


def text_len(o):
    t = o.get_text_iface()
    return Atspi.Text.get_character_count(t) if t else 0


def protected(o):
    """비밀번호 칸이거나, 이름이 비밀 값을 가리키는 입력 칸."""
    if o.get_role() == Atspi.Role.PASSWORD_TEXT:
        return True
    return has(o, S.EDITABLE) and bool(SECRET.search(f"{name_of(o)} {o.get_description() or ''}"))


def action_names(o):
    a = o.get_action_iface()
    return [Atspi.Action.get_action_name(a, i) for i in range(a.get_n_actions())] if a else []


def box(o):
    c = o.get_component_iface()
    e = c.get_extents(Atspi.CoordType.SCREEN) if c else None
    return [e.x, e.y, e.width, e.height] if e and e.width > 1 and e.height > 1 and e.x > -10000 else None


def holds(b, x, y):
    return bool(b) and 0 <= x - b[0] < b[2] and 0 <= y - b[1] < b[3]


def xdo(*args, check=True, timeout=5):
    try:
        r = subprocess.run(["xdotool", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise Fail("INPUT_FAILED", "창 관리자가 답하지 않습니다.") from e
    if check and r.returncode:
        raise Fail("INPUT_FAILED", "키보드·마우스 입력이 되지 않았습니다.")
    return r.stdout.strip()


def windows():
    """화면에 있는 창 목록과 지금 쓰는 창. [(프로그램, 창)]"""
    found = []
    for app in kids(Atspi.get_desktop(0)):
        try:
            found += [(app, w) for w in kids(app) if w.get_role_name() in WINDOWS and has(w, S.SHOWING)]
        except GLib.Error:
            continue
    pid, title = xdo("getactivewindow", "getwindowpid", check=False), xdo("getactivewindow", "getwindowname", check=False)
    mine = [x for x in found if str(x[0].get_process_id()) == pid]
    # 창 관리자가 아는 활성 창이 기준이다. 제목이 아직 안 맞으면 프로그램이 알려 준 상태를 본다.
    for pool in (
        [x for x in mine if has(x[1], S.MODAL)],
        [x for x in mine if squash(x[1].get_name()) == squash(title)],
        [x for x in mine if has(x[1], S.ACTIVE)],
        mine,
        [x for x in found if has(x[1], S.ACTIVE)],
    ):
        if pool:
            return found, pool[-1]
    return found, None


def pane_of(o):
    """요소가 든 스크롤 영역의 위치."""
    p = o.get_parent()
    while p is not None and p.get_role_name() != "scroll pane":
        p = p.get_parent()
    return box(p) if p else None


def in_view(o):
    """줄이 실제로 눈에 보이는지. GTK 표는 화면 밖의 줄도 ‘보인다’고 알려 주므로 위치로 판단한다."""
    b, pane = box(o), pane_of(o)
    if not b or not pane:
        return bool(b)
    middle = b[1] + b[3] // 2
    return pane[1] <= middle < pane[1] + pane[3]


def lineage(o, top):
    """요소부터 top 까지, 안에서 밖으로."""
    out = [o]
    while o != top and (o := o.get_parent()) is not None:
        out.append(o)
    return out


def cover(o, page):
    """웹 화면에서 요소의 가운데를 덮고 있는 것과 그 이름. 덮이지 않았으면 None.

    접근성 행동은 덮인 것에도 듣는다. 사람은 누를 수 없는 것을 누르면 떠 있는 알림을 건너뛰게 된다(2026-12-22 B15).
    ponytail: 요소보다 네 배 넘게 큰 것만 덮개로 본다. 꾸민 확인란처럼 같은 크기의 장식을 겹쳐 둔 것은 누를 수 있다.
    """
    b, area = box(o), box(page)
    x, y = (b[0] + b[2] // 2, b[1] + b[3] // 2) if b else (-1, -1)
    if not holds(area, x, y):
        return None  # 화면을 넘겨야 보이는 것
    top = page.get_component_iface().get_accessible_at_point(x, y, Atspi.CoordType.SCREEN)
    if top is None:
        return None
    mine, above = lineage(o, page), lineage(top, page)
    if o in above or top in mine:
        return None
    above = [a for a in above if a not in mine]
    if max((c[2] * c[3] for a in above if (c := box(a))), default=0) < 4 * b[2] * b[3]:
        return None
    named = [n for a in reversed(above) if (n := name_of(a) or squash(text_of(a, 0, PREVIEW)))]
    return above[-1], named[0][:40] if named else "이름 없는 것"


def page_of(o):
    """요소가 든 웹 화면. 웹 화면이 아니면 None."""
    found = None
    while (o := o.get_parent()) is not None:
        if o.get_role_name() == "document web":
            found = o  # 화면 안의 화면(iframe)이면 바깥 것
    return found


def cell_text(c):
    if n := squash(c.get_name()) or squash(text_of(c, 0, PREVIEW)):
        return n
    return " ".join(dict.fromkeys(n for k in kids(c) if (n := cell_text(k))))


def rows(table, hidden):
    t = table.get_table_iface()
    if t is None:
        return
    cols = Atspi.Table.get_n_columns(t)
    heads = [squash(h.get_name()) if (h := Atspi.Table.get_column_header(t, c)) else "" for c in range(cols)]
    for r in range(min(Atspi.Table.get_n_rows(t), MAX_KIDS)):
        cells = [Atspi.Table.get_accessible_at(t, r, c) for c in range(cols)]
        cells = [(heads[i] or f"{i + 1}번째 칸", c) for i, c in enumerate(cells) if c is not None]
        shown = bool(cells) and has(cells[0][1], S.SHOWING) and in_view(cells[0][1])
        if not cells or not (shown or hidden):
            continue
        values = [(h, c, v) for h, c in cells if (v := cell_text(c))]
        if values:
            yield values[0][1], values[0][2], {h: v for h, _, v in values[1:]}, shown


def item(o, role, name, **extra):
    """요소 하나를 글로 옮긴다. 기본값(누를 수 있음, 선택 안 됨)은 적지 않는다."""
    d = {"role": role, "name": name[:PREVIEW], **extra}
    st = o.get_state_set()
    if not (st.contains(S.ENABLED) or st.contains(S.SENSITIVE)):
        d["enabled"] = False
    if st.contains(S.FOCUSED):
        d["focused"] = True
    if st.contains(S.SELECTED) and role in ("row", "list item", "page tab"):
        d["selected"] = True
    if st.contains(S.CHECKED):
        d["checked"] = True
    elif role in ("check box", "check menu item", "radio button", "radio menu item"):
        d["checked"] = False
    return o, d


def options(combo):
    """콤보 상자에 든 항목. 닫혀 있어도 읽을 수 있다."""
    return [(o, name_of(o)) for o in walk(combo) if o.get_role_name() in (*MENU_ITEMS, "list item", "table cell")]


def kind(o):
    """글을 쓰는 칸은 프로그램마다 역할 이름이 달라 text 하나로 부른다. Firefox 주소 칸은 combo box 다."""
    role = o.get_role_name()
    field = role in TEXTS - {"password text"} or (role == "combo box" and has(o, S.EDITABLE))
    return "text" if field else role


def elements(o, hidden=False, path=""):
    """쓸모 있는 요소만 차례로 낸다. 자리 잡기용 상자는 건너뛴다."""
    role = kind(o)
    shown = has(o, S.SHOWING)
    in_menu = role == "menu" or role in MENU_ITEMS
    if has(o, S.DEFUNCT) or not (shown or (hidden and (in_menu or role in TABLES or path))):
        return
    if role == "scroll pane" and o.get_name() == "Places":
        return  # 저장·열기 창의 바로 가기 목록. 작업 폴더 밖으로 가는 길이라 보여 주지 않는다
    if role == "document web" and shown:
        found, over = [e for c in kids(o) for e in elements(c, hidden, path)], []
        for x, d in found:
            if d.get("actions") and (by := cover(x, o)):
                d["covered_by"] = by[1]
                over.append(by)
        for x, d in found if over else ():
            up = lineage(x, o)
            if name := next((n for top, n in over if top in up), ""):
                d["inside"] = name  # 이름만 알려 주면 어느 단추가 거기 든 것인지 모른다
        yield from found
        return
    if role in TABLES:
        for cell, name, columns, visible in rows(o, hidden):
            extra = {"columns": columns} if columns else {}
            yield item(cell, "row", name, **extra, actions=["open", "select"], **({} if visible else {"visible": False}))
        return
    name = name_of(o)
    if in_menu:
        full = f"{path} > {name}" if path else name
        extra = {} if shown else {"visible": False}
        if name:
            yield item(o, role, full if hidden else name, actions=["click"], **extra)
        if role == "menu":
            for c in kids(o):
                yield from elements(c, hidden, full if hidden else "")
        return
    if role in TEXTS and protected(o):
        yield item(o, "password text", name, protected=True)
        return
    if role in TEXTS:
        text, size = text_of(o, 0, PREVIEW + 1), text_len(o)
        extra = {"text": text[:PREVIEW]}
        if size > PREVIEW:
            extra |= {"text_length": size, "more": f"앞 {PREVIEW}자만 보임. 나머지는 desktop_read_text 로 읽는다"}
        acts = [a for a in action_names(o) if a == "activate"]
        if has(o, S.EDITABLE):
            extra["editable"] = True
            acts = ["set_text", *acts]
        yield item(o, "text", name, **extra, actions=acts)
        return
    if role == "combo box" and (choices := [n for _, n in options(o) if n]):
        yield item(o, role, name, options=choices[:20], actions=["select"])
        return
    if role == "list item":
        said = [squash(text_of(x, 0, PREVIEW)) for x in walk(o) if x.get_role_name() == "label"]
        label = squash(o.get_name()) or " ".join(t for t in said if t) or name
        if label:
            yield item(o, role, label, actions=["select"])
        return
    if role == "label" and related(o, Atspi.RelationType.LABEL_FOR):
        for c in kids(o):  # 이름표는 가리키는 칸의 이름으로 보여 준다. 웹 양식은 그 칸이 이름표 안에 있기도 하다
            if kind(c) not in PLAIN:
                yield from elements(c, hidden, path)
        return
    if role in PLAIN:
        said = squash(text_of(o, 0, 400)) or name
        if said:
            label = label_of(o)
            yield item(o, role, label if label != said else "", text=said[:400])
        if role != "label":
            for c in kids(o):
                yield from elements(c, hidden, path)
        return
    if role == "page tab":
        if name:
            yield item(o, role, name, actions=["select"])
    elif role in LEAF:
        acts = action_names(o)
        hint = squash(o.get_description())
        extra = {"hint": hint[:60]} if hint and hint != name else {}
        if role in ("slider", "progress bar") and (v := o.get_value_iface()):
            extra["value"] = Atspi.Value.get_current_value(v)
        if name or acts:
            # Firefox 확인란의 행동 이름은 check, uncheck 다. 비워 두면 모델이 누를 수 없는 칸으로 안다
            yield item(o, role, name, **extra, actions=([a for a in acts if a in PREFER] or acts)[:2])
        return
    for c in kids(o):
        yield from elements(c, hidden, path)


# ── 화면 기억 ────────────────────────────────────────────────


def load():
    try:
        with open(STORE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def observe(menus=False):
    """지금 화면. (활성 창, 창 목록, 요소, 서명)"""
    found, active = windows()
    els = list(elements(active[1], menus)) if active else []
    # 닫힌 메뉴까지 봤는지와 상관없이 같은 화면이면 같은 서명이 나와야 한다.
    plain = [
        {k: v for k, v in d.items() if k not in ("focused", "visible")} | {"_": text_len(o), "_t": sha(text_of(o))}
        if d["role"] == "text"
        else {k: v for k, v in d.items() if k not in ("focused", "visible")}
        for o, d in (els if not menus else elements(active[1]) if active else [])
    ]
    seen = [[a.get_name(), squash(w.get_name())] for a, w in found]
    sig = sha(json.dumps([seen, squash(active[1].get_name()) if active else None, plain], ensure_ascii=False, sort_keys=True))
    return found, active, els, sig


def sha(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:24]


def remember(turn, sig, els, wins):
    """요소 번호표를 남기고 화면 번호를 돌려준다."""
    snaps = load()
    n = (snaps[-1]["n"] if snaps else 0) + 1
    key = lambda o, role, name: [o.get_process_id(), o.path, role, name]  # noqa: E731
    table = {str(i): key(o, d["role"], d["name"]) for i, (o, d) in enumerate(els, 1)}
    table |= {f"w{i}": key(w, "window", squash(w.get_name())) for i, (_, w) in enumerate(wins, 1)}
    snaps = [*snaps, {"n": n, "turn": turn, "sig": sig, "els": table}][-KEEP:]
    with open(STORE + ".new", "w", encoding="utf-8") as f:
        json.dump(snaps, f, ensure_ascii=False)
    os.replace(STORE + ".new", STORE)
    return n


def window_info(n, i, app, w, active):
    d = {"id": f"s{n}-w{i}", "application": app.get_name(), "title": squash(w.get_name())}
    if w.get_role_name() not in ("frame", "window"):
        d["kind"] = w.get_role_name()
    if active and w == active[1]:
        d["active"] = True
        if has(w, S.MODAL):
            d["blocks_others"] = True
    return d


def state(q, seen=None):
    found, active, els, sig = seen or observe(q.get("menus", False))
    limit = q.get("limit", 80)
    n = remember(q["turn"], sig, els[:limit], found)
    out = {
        "snapshot_id": f"s{n}",
        "active_window": active and {"application": active[0].get_name(), "title": squash(active[1].get_name())},
        "windows": [window_info(n, i, a, w, active) for i, (a, w) in enumerate(found, 1)],
        "elements": [
            {"id": f"s{n}-{i}", **d, **({"box": box(o)} if q.get("detail") else {})}
            for i, (o, d) in enumerate(els[:limit], 1)
        ],
        "signature": sig,
    }
    if len(els) > limit:
        out["omitted"] = len(els) - limit
    return out


def settle(q):
    """화면이 더 바뀌지 않을 때까지 잠깐 기다린 뒤 읽는다."""
    last = observe(q.get("menus", False))
    for _ in range(10):
        time.sleep(0.15)
        now = observe(q.get("menus", False))
        if now[3] == last[3]:
            return now
        last = now
    return last


def parent_window(o):
    """프로그램 바로 아래의 창. 저장 창 안의 위젯도 역할 이름이 ‘file chooser’라 역할로는 가릴 수 없다."""
    while o is not None and (up := o.get_parent()) is not None and up.get_role() != Atspi.Role.APPLICATION:
        o = up
    return o


def resolve(q, element_id):
    """번호를 실제 요소로 바꾼다. 화면이 바뀌었거나 요소가 달라졌으면 거절한다."""
    m = re.fullmatch(r"s(\d+)-(w?\d+)", element_id or "")
    snaps = load()
    snap = next((s for s in snaps if m and s["n"] == int(m[1])), None)
    if snap is None or m[2] not in snap["els"]:
        raise Fail("UNKNOWN_ELEMENT", f"그런 요소 번호가 없습니다: {element_id}. 지금 화면의 번호를 쓰세요.")
    given = [s["n"] for s in snaps if s["turn"] < q["turn"]]  # 모델이 이미 받아 본 화면
    if given and snap["n"] < given[-1] and observe()[3] != snap["sig"]:
        raise Fail("STALE_ELEMENT", "화면이 바뀌어 이전 번호는 쓸 수 없습니다. 지금 화면의 번호를 쓰세요.")
    pid, path, role, name = snap["els"][m[2]]
    app = next((a for a in kids(Atspi.get_desktop(0)) if a.get_process_id() == pid), None)
    o = next((x for x in walk(app) if x.path == path), None) if app else None
    if app is None:
        raise Fail("ELEMENT_GONE", "그 프로그램이 꺼졌습니다. 저장하지 않은 글은 남아 있지 않으니 다시 열면 처음부터 해야 합니다.")
    if o is None or has(o, S.DEFUNCT):
        raise Fail("ELEMENT_GONE", f"‘{name or role}’ 요소가 화면에서 사라졌습니다.")
    return o, role, name


def unblocked(win):
    """같은 프로그램에서 가장 나중에 뜬 대화상자가 이 창을 막고 있는지 본다."""
    modals = [w for w in kids(win.get_application()) if w.get_role_name() in WINDOWS and has(w, S.SHOWING, S.MODAL)]
    if modals and modals[-1] != win:
        title = squash(modals[-1].get_name()) or "알림"
        raise Fail("BLOCKED_BY_DIALOG", f"‘{title}’ 대화상자가 열려 있어 먼저 답해야 합니다.")


def ready(o, role, name):
    """지금 실제로 조작할 수 있는지 본다."""
    unblocked(parent_window(o))
    if not has(o, S.SHOWING) and role not in MENU_ITEMS and role not in ("menu", "row"):
        raise Fail("NOT_VISIBLE", f"‘{name or role}’ 요소가 지금 화면에 보이지 않습니다.")
    if not (has(o, S.ENABLED) or has(o, S.SENSITIVE)):
        raise Fail("DISABLED", f"‘{name or role}’ 요소는 지금 꺼져 있어 누를 수 없습니다.")
    if role in LEAF | MENU_ITEMS and name_of(o)[:PREVIEW] != name.split(" > ")[-1]:
        raise Fail("CHANGED", f"‘{name}’이었던 요소가 ‘{name_of(o)}’(으)로 바뀌었습니다.")
    if role == "password text" or (role == "text" and protected(o)):
        raise Fail("PROTECTED", "비밀번호나 인증 값을 적는 칸은 읽거나 쓰지 않습니다. 사용자가 직접 입력해야 합니다.")
    if (page := page_of(o)) and (by := cover(o, page)):
        raise Fail("COVERED", f"‘{name or role}’ 위를 ‘{by[1]}’이(가) 덮고 있어 누르지 않았습니다. 덮고 있는 것부터 읽고 처리하세요.")


# ── 조작 ─────────────────────────────────────────────────────


def open_items(roles=MENU_ITEMS):
    """지금 펼쳐진 메뉴의 항목. 오른쪽 단추 메뉴는 활성 창이 아니라 따로 뜬 창(role window)에 있다."""
    found, active = windows()
    tops = [w for _, w in found if w.get_role_name() == "window"] + ([active[1]] if active else [])
    return [x for w in tops for x in walk(w) if x.get_role_name() in roles and has(x, S.SHOWING)]


def uncover(o, role):
    """마우스와 키는 맨 위에 있는 것에 들어간다. 판정한 요소가 맨 위에 오게 한다.

    2026-12-21 실제 작업에서 열린 메뉴에 가린 파일을 누르다 그 위의 Close Window 를 눌렀다. Save 나 Remove 였으면
    승인 없이 저장하거나 지웠을 것이다.
    """
    if role != "menu" and role not in MENU_ITEMS:
        for _ in range(4):
            if not open_items():
                break
            xdo("key", "--clearmodifiers", "Escape")
            time.sleep(0.2)
        else:
            raise Fail("MENU_OPEN", "열린 메뉴가 닫히지 않아 누르지 않았습니다. Escape 로 먼저 닫으세요.")
    win, now = parent_window(o), windows()[1]
    if now and now[1] != win:
        do_focus(win, "window", "", {})
        if (now := windows()[1]) and now[1] != win:
            raise Fail("COVERED", "다른 창이 앞을 가리고 있어 누르지 않았습니다. desktop_focus_window 로 창을 먼저 바꾸세요.")


def mouse(o, times=1):
    """보조 수단. 요소의 가운데를 누른다."""
    b = box(o)
    if not b or not has(o, S.SHOWING):
        raise Fail("UNSUPPORTED", "이 요소는 접근성 행동도 화면 위치도 알려 주지 않아 조작할 수 없습니다.")
    x, y = b[0] + b[2] // 2, b[1] + b[3] // 2
    over = [name_of(i) for i in open_items() if i != o and holds(box(i), x, y)]
    if over:
        raise Fail("COVERED", f"펼쳐진 메뉴의 ‘{over[0]}’에 가려 누르지 않았습니다. Escape 로 메뉴를 먼저 닫으세요.")
    xdo("mousemove", "--sync", str(x), str(y))
    xdo("click", "--repeat", str(times), "--delay", "80", "1")
    return "mouse"


def open_menus(o):
    """닫힌 메뉴 안의 항목이면 위에서부터 차례로 펼친다."""
    above = []
    up = o.get_parent()
    while up is not None and up.get_role_name() == "menu":
        above.insert(0, up)
        up = up.get_parent()
    for menu in above:
        if not any(has(c, S.SHOWING) for c in kids(menu)):
            Atspi.Action.do_action(menu.get_action_iface(), 0)
            for _ in range(15):
                time.sleep(0.1)
                if any(has(c, S.SHOWING) for c in kids(menu)):
                    break


def do_invoke(o, role, name, q):
    """단추와 메뉴는 접근성 행동으로 누른다.

    메뉴 항목·목록의 줄·입력 칸은 누르는 즉시 대화상자를 띄울 수 있다. GTK3 는 접근성 요청을 처리하던 중에
    대화상자가 열리면 다음 키 입력에서 멈춰 버리므로(실측, docs/EXAONE_COMPUTER_USE.md) 일반 입력으로 누른다.
    """
    names, want = action_names(o), q.get("action")
    if role == "row":  # 줄의 행동은 우리가 목록에 적어 준 두 가지다
        names = ["open", "select"]
        if want == "select":
            return do_select(o, role, name, {})
    if want and want not in names:
        raise Fail("UNSUPPORTED", f"‘{want}’ 행동을 지원하지 않습니다. 가능한 행동: {names or '없음'}")
    if role in MENU_ITEMS:
        open_menus(o)
        return {"method": "accessibility:open menu + " + mouse(o)}
    if role == "row":
        before = [w.get_name() for _, w in windows()[0]]
        how = mouse(o, times=2)
        for _ in range(40):  # 파일을 열면 다른 프로그램이 새로 켜질 수 있다
            time.sleep(0.1)
            if [w.get_name() for _, w in windows()[0]] != before:
                break
        return {"method": how}
    if role == "text" and "activate" in names:
        Atspi.Component.grab_focus(o.get_component_iface())
        xdo("key", "--clearmodifiers", "Return")
        return {"method": "keyboard"}
    if not names:
        return {"method": mouse(o)}
    pick = want or next((p for p in PREFER if p in names), names[0])
    ok = Atspi.Action.do_action(o.get_action_iface(), names.index(pick))
    if not ok:
        raise Fail("ACTION_FAILED", f"프로그램이 ‘{pick}’ 행동을 받아들이지 않았습니다.")
    return {"method": f"accessibility:{pick}"}


def do_set_text(o, role, name, q):
    if not has(o, S.EDITABLE):
        raise Fail("NOT_EDITABLE", "글을 쓸 수 없는 요소입니다.")
    text, find = q["text"], q.get("find")
    if find:
        if text_len(o) > MAX_TEXT:
            raise Fail("TOO_LONG", f"글이 {MAX_TEXT:,}자를 넘어 일부만 안전하게 고칠 수 없습니다.")
        old = text_of(o)
        if (n := old.count(find)) != 1:
            raise Fail("FIND_TEXT", f"바꿀 글이 본문에 {n}번 나옵니다. 정확히 한 번 나오는 글을 적으세요.")
        text = old.replace(find, text)
    e = o.get_editable_text_iface()
    # 사람이 칸을 누르고 쓰듯 초점을 먼저 준다. 초점 없이 쓰면 되돌려 놓는 칸이 있다(파일 관리자의 주소 칸).
    Atspi.Component.grab_focus(o.get_component_iface())
    def written():
        for _ in range(10):
            if text_of(o).rstrip("\n") == text.rstrip("\n"):
                return True
            time.sleep(0.1)
        return False

    if e is not None and Atspi.EditableText.set_text_contents(e, text) and written():
        return {"method": "accessibility:set_text", "text_length": text_len(o)}
    # 글 바꾸기를 지원하지 않거나, 했다고 답하고 바꾸지 않는 칸(Firefox 주소 칸)에는 클립보드로 붙여 넣는다.
    if has(o, S.FOCUSED):
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=text.encode(), stdout=subprocess.DEVNULL, timeout=5)
        xdo("key", "--clearmodifiers", "ctrl+a", "ctrl+v")
        if written():
            return {"method": "keyboard", "text_length": text_len(o)}
    raise Fail("TEXT_MISMATCH", "쓴 글이 화면에 그대로 들어가지 않았습니다. 지금 내용을 확인하세요.")


def pick_option(o, role, name, want):
    """고를 항목과 그것을 담은 목록. (담은 것, 순서, 항목)"""
    if role == "combo box":
        found = [(i, x) for i, (x, n) in enumerate(options(o)) if n == want]
    elif role in TABLES | {"list", "list box"}:
        found = [(x.get_index_in_parent(), x) for x, d in elements(o) if d["name"] == want]
    else:
        return o.get_parent(), o.get_index_in_parent(), o
    if not found:
        raise Fail("NO_ITEM", f"목록에 ‘{want}’ 항목이 없습니다.")
    return o, *found[0]


def do_select(o, role, name, q):
    if role not in CHOICES:
        raise Fail("UNSUPPORTED", "고르는 요소가 아닙니다. 누르려면 desktop_invoke_element 를 쓰세요.")
    holder, index, target = pick_option(o, role, name, q.get("item"))
    while holder is not None and role == "row" and holder.get_role_name() not in TABLES:
        index, holder = holder.get_index_in_parent(), holder.get_parent()
    if role == "combo box":
        ok = Atspi.Selection.select_child(o.get_selection_iface(), index) if o.get_selection_iface() else False
        if not ok:
            raise Fail("UNSUPPORTED", "이 목록은 고르기를 지원하지 않습니다.")
        return {"method": "accessibility:select"}
    if holder and holder.get_selection_iface():
        Atspi.Selection.clear_selection(holder.get_selection_iface())  # 앞서 고른 것이 남으면 여러 개가 된다
    table = holder and holder.get_table_iface()
    if table:
        row = index // max(1, Atspi.Table.get_n_columns(table)) - 1
        Atspi.Table.add_row_selection(table, row)
    elif holder and holder.get_selection_iface():
        Atspi.Selection.select_child(holder.get_selection_iface(), index)
    time.sleep(0.15)
    chosen = {"selected": name if q.get("item") is None else q["item"]}
    if has(target, S.SELECTED):
        return {"method": "accessibility:select", **chosen}
    return {"method": mouse(target), **chosen}


def do_scroll(o, role, name, q):
    pane = o
    while pane is not None and pane.get_role_name() != "scroll pane":
        pane = pane.get_parent()
    if pane is None:
        _, active = windows()
        panes = [x for x in walk(active[1]) if x.get_role_name() == "scroll pane" and has(x, S.SHOWING)] if active else []
        pane = max(panes, key=lambda x: (box(x) or [0, 0, 0, 0])[3], default=None)
    if pane is None:
        raise Fail("NO_SCROLL", "넘길 수 있는 부분이 없습니다.")
    sign = -1 if q["direction"] == "up" else 1
    for bar in kids(pane):
        v = bar.get_value_iface()
        if bar.get_role_name() == "scroll bar" and has(bar, S.VERTICAL) and v:
            now, top = Atspi.Value.get_current_value(v), Atspi.Value.get_maximum_value(v)
            page = (box(pane) or [0, 0, 0, 300])[3] * 0.9 * q["pages"]
            goal = max(Atspi.Value.get_minimum_value(v), min(top, now + sign * page))
            Atspi.Value.set_current_value(v, goal)
            after = Atspi.Value.get_current_value(v)
            if after != now or goal == now:
                return {"method": "accessibility:value", "moved": after != now}
    b = box(pane)
    if not b:
        raise Fail("NO_SCROLL", "넘길 수 있는 부분이 없습니다.")
    xdo("mousemove", str(b[0] + b[2] // 2), str(b[1] + b[3] // 2))
    xdo("click", "--repeat", str(5 * q["pages"]), "--delay", "30", "4" if sign < 0 else "5")
    return {"method": "mouse"}


def x_window(w):
    """접근성 창에 맞는 X 창 번호. 창 관리자에게 부탁할 때 쓴다."""
    pid, title = str(w.get_process_id()), squash(w.get_name())
    ids = xdo("search", "--onlyvisible", "--pid", pid, "--name", ".", check=False).split()
    ids = [i for i in ids if xdo("getwindowpid", i, check=False) == pid]
    same = [i for i in ids if squash(xdo("getwindowname", i, check=False)) == title]
    if not same:
        raise Fail("WINDOW_GONE", "그 창을 찾지 못했습니다.")
    return same[-1]


def do_focus(o, role, name, q):
    unblocked(o)
    xdo("windowactivate", x_window(o))
    for _ in range(10):
        if (now := windows()[1]) and now[1] == o:
            break
        time.sleep(0.1)
    return {"method": "window"}


def do_close(o, role, name, q):
    """강제로 끄지 않고 창 닫기를 부탁한다. 저장하지 않은 글이 있으면 프로그램이 묻는다."""
    do_focus(o, role, name, q)
    xdo("key", "--clearmodifiers", "alt+F4")
    return {"method": "window"}


ACTS = {
    "invoke": do_invoke,
    "set_text": do_set_text,
    "select": do_select,
    "scroll": do_scroll,
    "focus": do_focus,
    "close": do_close,
}


# ── 요청 ─────────────────────────────────────────────────────


def spot():
    """커서와 스크롤 위치. 글자는 그대로여도 커서가 움직였으면 일어난 일이 있는 것이다."""
    _, active = windows()
    out = []
    for o in walk(active[1]) if active else []:
        if has(o, S.FOCUSED) and (t := o.get_text_iface()):
            out.append(Atspi.Text.get_caret_offset(t))
        elif o.get_role_name() == "scroll bar" and has(o, S.SHOWING) and (v := o.get_value_iface()):
            out.append(round(Atspi.Value.get_current_value(v)))
    return out


def after_act(q, before, at):
    """행동한 뒤의 화면. 창이 닫히는 사이에는 사라진 요소를 읽다 실패하거나, 아직 그대로인 화면을 읽을 수 있다."""
    for last in (False,) * 4 + (True,):
        time.sleep(0.1)
        try:
            now, where = settle(q), spot()
            if last or now[3] != before or where != at:
                return now, where, state(q, now)
        except GLib.Error:  # 행동은 이미 했다. 읽지 못한 것을 못 한 일로 알리지 않는다
            if last:
                raise


def aim(q):
    """행동할 요소를 찾아 지금 눌러도 되는지 본다. 여러 번 해도 된다: 가린 메뉴가 있을 때만 닫고, 요소는 매번 다시 찾는다."""
    o, role, name = resolve(q, q["id"])
    if role == "window":
        if q["verb"] not in ("focus", "close"):
            raise Fail("UNSUPPORTED", "창에는 앞으로 가져오기와 닫기만 할 수 있습니다.")
    else:
        if q["verb"] in ("focus", "close"):
            raise Fail("UNSUPPORTED", "창 번호(s1-w1 모양)를 주세요.")
        ready(o, role, name)
        uncover(o, role)
    return o, role, name


def op_act(q):
    before, at = steady(lambda: (observe()[3], spot()))
    if q["verb"] == "key":
        if steady(windows)[1] is None:
            raise Fail("NO_WINDOW", "열린 창이 없습니다. 먼저 프로그램을 여세요.")
        if q["expect"] != before:
            raise Fail("STALE_SCREEN", "키를 누르기 직전에 화면이 바뀌어 누르지 않았습니다. 지금 화면을 보고 다시 정하세요.")
        xdo("key", "--clearmodifiers", "--repeat", str(q["repeat"]), "--delay", "40", q["key"])
        done = {"method": "keyboard"}
    elif q["verb"] == "scroll" and not q.get("id"):
        done = do_scroll(None, "", "", q)
    else:
        o, role, name = steady(aim, q)
        done = ACTS[q["verb"]](o, role, name, q)
    now, after, seen = after_act(q, before, at)
    return {**done, "changed": now[3] != before or after != at, "spot": after, "state": seen}


def op_read(q):
    o, role, name = resolve(q, q["id"])
    if role == "password text" or protected(o):
        raise Fail("PROTECTED", "비밀번호나 인증 값을 적는 칸은 읽지 않습니다.")
    size, start = text_len(o), q["offset"]
    if o.get_text_iface() is None:
        return {"text": cell_text(o) or name, "text_length": len(name)}
    text = text_of(o, start, q["size"])
    more = {"next_offset": start + len(text)} if start + len(text) < size else {}
    return {"text": text, "text_length": size, **more}


def op_find(q):
    """닫힌 메뉴와 화면 밖의 줄까지 이름으로 찾는다."""
    found, active = windows()
    want, role = squash(q["text"]).lower(), q.get("role")
    sig = observe()[3]
    hits = []
    for o, d in elements(active[1], hidden=True) if active else []:
        body = " ".join([d["name"], d.get("text", ""), d.get("hint", ""), d.get("inside", ""), *map(str, d.get("columns", {}).values())])
        if want in body.lower() and role in (None, d["role"]):
            hits.append((o, d))
    n = remember(q["turn"], sig, hits[:20], found)
    return {
        "snapshot_id": f"s{n}",
        "matches": [{"id": f"s{n}-{i}", **d, "box": box(o)} for i, (o, d) in enumerate(hits[:20], 1)],
        "total": len(hits),
        "signature": sig,
    }


def front(x, y, found):
    """그 자리에서 맨 위에 있는 프로그램 창. 바탕이나 작업 표시줄처럼 접근성으로 읽을 수 없는 것이면 None.

    X 창과 접근성 창은 위치로 맞춘다. 덮어쓰기를 묻는 창은 X 창 이름이 비어 있어 이름으로는 찾을 수 없다.
    """
    ask = lambda *cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout  # noqa: E731
    for i in reversed(re.findall(r"0x[0-9a-f]+", ask("xprop", "-root", "_NET_CLIENT_LIST_STACKING"))):
        seen = ask("xwininfo", "-id", i)
        if "IsViewable" not in seen:
            continue  # 최소화한 창
        area = [int(v) for v in re.findall(r"(?:Absolute upper-left [XY]|Width|Height): +(-?\d+)", seen)]
        pid, title = xdo("getwindowpid", i, check=False), squash(xdo("getwindowname", i, check=False))
        off = lambda w: sum(abs(a - b) for a, b in zip(box(w), area, strict=True))  # noqa: B023, E731
        near = [s for s in found if str(s[0].get_process_id()) == pid and box(s[1]) and off(s[1]) <= FRAME]
        # 제목 표시줄과 테두리(왼쪽, 오른쪽, 위, 아래)까지가 그 창이다
        l, r, t, b = ([int(v) for v in re.findall(r"\d+", ask("xprop", "-id", i, "_NET_FRAME_EXTENTS"))] + [0] * 4)[:4]
        if holds([area[0] - l, area[1] - t, area[2] + l + r, area[3] + t + b], x, y):
            return min(near, key=lambda s: (squash(s[1].get_name()) != title, off(s[1])), default=None)  # noqa: B023
    return None


def depth(o):
    n = 0
    while (o := o.get_parent()) is not None:
        n += 1
    return n


def under(x, y):
    """그 자리를 누르면 실제로 눌릴 것. (프로그램, 창, 요소, 역할, 이름). 읽을 수 있는 창이 없으면 None, 창의 빈 곳이면
    요소가 None 이다.

    펼친 메뉴, 맨 위 창, 그 안의 가장 작은 요소 순으로 본다.
    """
    found, active = windows()
    if hits := [o for o in open_items((*MENU_ITEMS, "menu")) if holds(box(o), x, y)]:
        o = max(hits, key=depth)  # 하위 메뉴는 부모 메뉴의 항목을 덮고 뜬다
        return *(active or (o.get_application(), parent_window(o))), o, o.get_role_name(), name_of(o)
    if any(w.get_role_name() == "window" and holds(box(w), x, y) for _, w in found):
        raise Fail("UNKNOWN_SPOT", "잠깐 떠 있는 목록이라 무엇을 누르는지 읽을 수 없습니다. 글을 끝까지 입력하거나 Escape 로 닫으세요.")
    if (win := front(x, y, found)) is None:
        return None
    if win[1].get_role_name() == "file chooser":  # elements 가 일부러 빼는 바로 가기 목록
        for o in walk(win[1]):
            if o.get_role_name() == "scroll pane" and o.get_name() == "Places" and holds(box(o), x, y):
                return *win, o, "list item", "Places"
    spots = []
    for o, d in elements(win[1]):
        b = box(o)
        if b and d["role"] == "row" and (pane := pane_of(o)):  # 요소는 이름 칸이지만 크기나 날짜 칸을 눌러도 그 줄이다
            b = [pane[0], b[1], pane[2], b[3]]
        if holds(b, x, y):
            spots.append((b[2] * b[3], len(spots), o, d))
    if not spots:
        return *win, None, "", ""
    _, _, o, d = min(spots)
    return *win, o, d["role"], d["name"]


def op_look(q):
    """조작하기 전에 정책이 볼 사실. at 은 화면의 그 자리(비우면 마우스가 있는 자리), id 는 요소 번호다.

    둘 다 없으면 키를 받을 요소(초점)를 본다.
    """
    found, active, _, sig = observe()
    if "at" in q:
        at = q["at"] or [int(v) for v in re.findall(r"[XY]=(\d+)", xdo("getmouselocation", "--shell"))[:2]]
        if (spot := under(*at)) is None:
            return {"role": "background", "name": "", "application": "", "window": "", "signature": sig}
        app, win, o, role, name = spot
    elif q.get("id"):
        o, role, name = resolve(q, q["id"])
        if role != "window":
            ready(o, role, name)
        win, app = o if role == "window" else parent_window(o), o.get_application()
    elif active:
        app, win = active
        o = next((x for x in walk(win) if has(x, S.FOCUSED)), None)
        role, name = (kind(o), name_of(o)) if o else ("", "")
    else:
        raise Fail("NO_WINDOW", "열린 창이 없습니다. 먼저 프로그램을 여세요.")
    inside = list(elements(win)) if win else []
    frames = [w for _, w in found if w.get_role_name() == "frame" and w.get_application() == app]
    # 저장될 글. 문서 창에서는 그 창의 보이는 글이고, 대화상자에서는 어느 문서인지 몰라 모든 창의 글을 본다.
    docs = [
        max((x for x in walk(w) if x.get_role_name() == "text" and has(x, S.SHOWING)), key=text_len, default=None)
        for w in ([win] if win in frames else frames)
    ]
    body = "\0".join(text_of(x) for x in docs if x is not None)
    files = app.get_name() == "pcmanfm"
    out = {
        "role": role,
        "name": name,
        "application": app.get_name(),
        "window": squash(win.get_name()) if win else "",
        "window_kind": win.get_role_name() if win else "",
        "labels": " ".join(d["text"] for _, d in inside if d["role"] in PLAIN)[:600],
        "buttons": [d["name"] for _, d in inside if d["role"] in ("button", "push button")][:20],
        "document_sha": sha(body),
        "document_bytes": len(body.encode()),
        "titles": [squash(w.get_name()) for a, w in found if a == app],
        "menu_open": bool(open_items()),
        "protected": o is not None and protected(o),
        "signature": sig,
    }
    if files:  # 화면 밖의 줄도 골라져 있을 수 있다. 지울 때 무엇이 지워지는지 모두 알려야 한다
        rows_ = [d for _, d in elements(win, hidden=True) if d["role"] == "row"] if win else []
        out["selected"] = [d["name"] for d in rows_ if d.get("selected")]
    if files or out["window_kind"] == "file chooser":  # 파일 이름 칸이나 주소 칸
        out["file_name"] = next((text_of(x) for x, d in inside if d["role"] == "text" and d.get("editable")), "")
    if role == "row":
        out["columns"] = next((d.get("columns", {}) for x, d in inside if x == o), {})
    if role == "text" and not out["protected"]:
        out["text"] = text_of(o, 0, MAX_PATH)  # 앞부분만 보면 긴 경로 끝의 /../.. 를 놓친다
        out["hint"] = squash(o.get_description())
    return out


def lines(o):
    """지금 보이는 줄마다 글과 자리. 긴 문서라도 화면에 나온 만큼만 본다."""
    b, t = box(o), o.get_text_iface()
    if not b or t is None:
        return
    at = lambda x, y: Atspi.Text.get_offset_at_point(t, x, y, Atspi.CoordType.SCREEN)  # noqa: E731
    size = text_len(o)
    first, last = at(b[0] + 2, b[1] + 2), at(b[0] + b[2] - 2, b[1] + b[3] - 2)
    first, last = max(first, 0), last if last > 0 else size
    text = text_of(o, 0, size)
    first = text.rfind("\n", 0, first) + 1  # 줄 가운데서 시작하지 않게 줄 앞으로 물린다
    end = text.find("\n", last)
    for line in text[first : end if end >= 0 else size].split("\n"):
        if line.strip():
            r = Atspi.Text.get_range_extents(t, first, first + len(line), Atspi.CoordType.SCREEN)
            yield {"text": line, "box": [r.x, r.y, r.width, r.height] if r and r.width > 0 and r.height > 0 else b}
        first += len(line) + 1


def op_texts(_q):
    """보이는 모든 창의 글과 자리. 화면 그림에서 개인정보를 가릴 때 쓴다."""
    out = []
    for _, w in windows()[0]:
        if b := box(w):
            out.append({"text": w.get_name() or "", "box": [b[0] - 4, b[1] - 32, b[2] + 8, 34]})  # 제목 줄
        for o in walk(w):
            if not has(o, S.SHOWING) or not (b := box(o)):
                continue
            if protected(o):
                out.append({"text": "", "box": b, "secret": True})
            elif kind(o) in TEXTS:
                out += lines(o)
            elif said := (text_of(o, 0, MAX_PATH) or name_of(o)).replace("\ufffc", "").strip():
                out.append({"text": said, "box": b})
    return {"rows": out}


def op_xdo(q):
    """판정한 화면 그대로일 때만 입력한다. 그사이 뜬 대화상자에 엉뚱한 답을 하지 않는다. 인자는 컨테이너 밖에서 만든다."""
    if steady(observe)[3] != q["expect"]:
        raise Fail("STALE_SCREEN", "누르기 직전에 화면이 바뀌어 누르지 않았습니다. 지금 화면을 보고 다시 정하세요.")
    xdo(*q["args"], timeout=20)
    return {}


def op_forget(_q):
    """사용자가 화면을 직접 만졌다. 이전 번호를 모두 버려 지금 화면부터 다시 읽게 한다."""
    last = load()[-1:]
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump([{**s, "turn": 0, "sig": "", "els": {}} for s in last], f)
    return {}


def main():
    q = json.load(sys.stdin)
    Atspi.init()
    Atspi.set_timeout(3000, 5000)
    screen = lambda q: state(q, settle(q))  # noqa: E731
    reads = {"state": screen, "find": op_find, "look": op_look, "read": op_read, "texts": op_texts}
    acts = {"act": op_act, "forget": op_forget, "xdo": op_xdo}
    try:
        out = steady(reads[q["op"]], q) if q["op"] in reads else acts[q["op"]](q)
    except Fail as e:
        out = {"error": e.code, "message": e.message}
    except GLib.Error as e:
        out = {"error": "UI_NO_ANSWER", "message": f"프로그램이 답하지 않습니다: {e.message[:120]}"}
    if "error" in out and q["op"] not in ("look", "xdo", "texts"):
        # 실패했으면 추측하지 않도록 지금 화면을 함께 돌려준다.
        try:
            out["state"] = steady(screen, q)
        except (GLib.Error, Fail):
            pass
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
