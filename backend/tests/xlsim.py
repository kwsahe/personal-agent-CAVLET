"""키보드와 마우스에 Excel 처럼 답하는 가짜 Excel. 제어 코드(app/host/excel.py)가 누르는 차례를 실제 Excel 없이 돌려 본다.

여기에 적은 것은 우리가 아는 Excel 의 동작이다. 실제 Excel 이 그대로인지는 단계 A(드라이버 시험)에서만 확인된다.
"""

import datetime as dt
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import openpyxl
from openpyxl.chart import BarChart, DoughnutChart, LineChart, PieChart
from openpyxl.chart.data_source import AxDataSource, StrRef
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.series_factory import SeriesFactory
from openpyxl.formatting.rule import CellIsRule as _Rule
from openpyxl.styles import Alignment, Font, PatternFill

sys.path.append(str(Path(__file__).resolve().parents[2]))
from demo.benchmark import xl_calc

from app.host import excel, paper, xl
from app.host.cells import COLUMNS, Area, letters

FRAME, DIALOG, MENU = 100, 200, 300
PLAIN = {"number": "General", "bold": False, "size": 11.0, "color": "#000000", "fill": "", "align": "", "wrap": False,
         "merge": False, "border": -4142, "rules": 0}  # fmt: skip


class Clock:
    now = 0.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        self.now += 0.001
        return self.now


def entered(text):
    """Excel 이 친 글을 값으로 바꾸는 규칙."""
    if text.startswith("="):
        return re.sub(r"[a-z.]+(?=\()", lambda m: m[0].upper(), text)
    if text.startswith("'"):
        return text[1:]
    if re.fullmatch(r"[-+]?[\d,]+(\.\d+)?%?", text):
        n = float(text.replace(",", "").rstrip("%")) / (100 if text.endswith("%") else 1)
        return n
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        try:
            return dt.date(*map(int, m.groups()))
        except ValueError:
            return text
    return text


class Sim:
    """창 하나, 통합 문서 하나."""

    def __init__(self, sheets=None, path=""):
        self.sheets = sheets or {"Sheet1": {}}
        self.styles, self.charts, self.widths, self.rules = {}, [], {}, []
        self.counted = None  # 셈해 둔 값. 키를 누르면 버린다
        self.active, self.sel, self.cell = next(iter(self.sheets)), [Area(1, 1, 1, 1)], (1, 1)
        self.edit, self.hint, self.dialog, self.ribbon, self.clip = None, "", None, None, None
        self.picked, self.part, self.filters, self.freeze = None, "area", {}, False
        self.path, self.saved, self.alive, self.log = path, True, True, []
        self.start_screen = False
        self.point = (0, 0)
        self.clock = Clock()
        self.guard = SimpleNamespace(gate=lambda: None)

    # ── 칸 ──

    def raw(self, sheet, r, c):
        return self.sheets[sheet].get((r, c))

    def put(self, r, c, v, sheet=None):
        cells = self.sheets[sheet or self.active]
        if v is None or v == "":
            cells.pop((r, c), None)
        else:
            cells[r, c] = v
        self.saved = False

    def calc(self):
        self.counted = self.counted or xl_calc.Book(self.sheets)
        return self.counted

    def spots(self):
        for a in self.sel:
            for r in range(a.top, min(a.bottom, 3000) + 1):
                for c in range(a.left, min(a.right, 60) + 1):
                    yield r, c

    def style(self, **kw):
        for r, c in self.spots():
            self.styles.setdefault((self.active, r, c), dict(PLAIN)).update(kw)
        self.saved = False

    def alert(self, text):
        self.dialog = {"title": "Microsoft Excel", "text": text, "typed": ""}

    # ── 손 ──

    def type(self, text):
        self.log.append(("type", text))
        if self.dialog:
            self.dialog["typed"] = self.dialog["typed"] + text if not self.dialog.pop("all", False) else text
        elif self.ribbon is not None:
            self.ribbon += text
        elif self.picked:
            self.edit = (self.edit or "") + text
        else:
            self.edit = (self.edit or "") + text
            above = [v for (r, c), v in self.sheets[self.active].items() if c == self.cell[1] and isinstance(v, str)]
            self.hint = next((v[len(self.edit) :] for v in above if v.startswith(self.edit) and v[:1] != "="), "")

    def commit(self):
        text, self.edit = self.edit + self.hint, None
        self.hint = ""
        if text.startswith("=") and (text.count("(") != text.count(")") or text.endswith(("+", "*", ","))):
            self.edit = text
            self.alert("이 수식에 문제가 있습니다.")
            return False
        self.put(*self.cell, entered(text))
        return True

    def step(self):
        """Tab. 여러 칸을 골라 두었으면 그 안에서 돈다."""
        r, c = self.cell
        if len(self.sel) == 1 and self.sel[0].size > 1:
            a = self.sel[0]
            c += 1
            if c > a.right:
                r, c = r + 1, a.left
            if r > a.bottom:
                r = a.top
        else:
            c += 1
            self.sel = [Area(r, c, r, c)]
        self.cell = (r, c)

    def click(self, times=1):
        self.log.append(("click", self.point))
        hit = next((c for c in self.charts if c["sheet"] == self.active and self.point[1] // 1000 == c["n"]), None)
        self.picked, self.part = hit, "title" if self.point[1] % 1000 == 1 else "area"

    def move(self, x, y):
        self.point = (x, y)

    def press(self, key):
        self.log.append(("key", key))
        self.counted = None
        if self.start_screen:
            self.start_screen = key != "ctrl+n"
        elif self.dialog:
            self.answer(key)
        elif key.startswith("alt+") and len(key) == 5 and self.edit is None:
            self.ribbon = key[-1]
            self.follow()
        elif self.ribbon is not None:
            if key == "escape":
                self.ribbon = None
                return
            self.ribbon += {"return": "\n", "down": "v"}.get(key, key)
            self.follow()
        elif self.edit is not None:
            self.editing(key)
        else:
            self.grid(key)

    def editing(self, key):
        if key == "delete":
            self.hint = ""
        elif key == "escape":
            self.edit, self.hint = None, ""
        elif key == "alt+return":
            self.edit += "\n"
        elif self.picked and key == "return":
            assert self.part == "title", "제목이 아닌 곳에 글을 쳤다"
            self.picked["title"], self.edit = self.edit, None
        elif self.edit.startswith("\0") and key == "return":
            old, new = self.active, self.edit[1:]
            self.sheets = {new if k == old else k: v for k, v in self.sheets.items()}
            self.active, self.edit = new, None
        elif key == "tab" and self.commit():
            self.step()

    def grid(self, key):
        a = self.sel[0]
        if key == "escape":
            self.picked = None
            if self.clip:
                self.clip = None
        elif key == "ctrl+g":
            self.picked = None
            self.dialog = {"title": "이동", "typed": ""}
        elif key == "tab":
            self.step()
        elif key == "delete":
            if self.picked:
                self.charts.remove(self.picked)
                self.picked = None
                return
            for r, c in self.spots():
                self.put(r, c, None)
        elif key == "ctrl+d":
            for r in range(a.top + 1, a.bottom + 1):
                for c in range(a.left, a.right + 1):
                    self.put(r, c, shifted(self.raw(self.active, a.top, c), r - a.top, 0))
        elif key in ("ctrl+c", "ctrl+x"):
            if self.picked:
                assert key == "ctrl+x"
                self.clip = ("chart", self.picked)
                self.charts.remove(self.picked)
                self.picked = None
            else:
                self.clip = ("cells", self.active, a)
        elif key in ("ctrl+v", "ctrl+shift+v"):
            self.paste("values" if "shift" in key else "all")
        elif key == "ctrl+alt+v":
            self.dialog = {"title": "선택하여 붙여넣기", "typed": "", "keys": []}
        elif key in ("ctrl+shift+equals", "ctrl+subtract"):
            self.shift(a, insert="shift" in key)
        elif key == "ctrl+shift+l":
            on = self.active not in self.filters
            self.filters.pop(self.active, None)
            if on:
                self.filters[self.active] = [a, None, ""]
        elif key == "alt+down":
            self.dialog = None
            self.ribbon = "filter:"
        elif key == "ctrl+b":
            now = self.styles.get((self.active, *self.cell), PLAIN)["bold"]
            self.style(bold=not now)
        elif key == "ctrl+1":
            self.dialog = {"title": "셀 서식", "typed": "", "keys": []}
        elif key == "shift+f11":
            name = f"Sheet{len(self.sheets) + 1}"
            order = list(self.sheets)
            order.insert(order.index(self.active), name)
            self.sheets = {n: self.sheets.get(n, {}) for n in order}
            self.active = name
            self.sel, self.cell = [Area(1, 1, 1, 1)], (1, 1)
        elif key == "alt+f1":
            self.add_chart()
        elif key == "f12":
            self.dialog = {"title": "다른 이름으로 저장", "typed": "", "file": True}
        elif key == "ctrl+s":
            self.write_file(self.path)
        else:
            raise AssertionError(f"가짜 Excel 이 모르는 키: {key}")

    # ── 리본 ──

    def follow(self):
        said, self.ribbon = self.ribbon, None
        plain = {
            "hal": {"align": "left"}, "hac": {"align": "center"}, "har": {"align": "right"}, "hba": {"border": 1},
            "hbn": {"border": -4142}, "hhn": {"fill": ""}, "hmc": {"merge": True}, "hmu": {"merge": False},
        }  # fmt: skip
        forms = {"how": "열 너비", "hoh": "행 높이", "hhm": "색", "hfcm": "색", "hom": "이동/복사", "jcc": "차트 종류 변경",
                 "jce": "데이터 원본 선택", "ass": "정렬", **{f"hl{k}": t for k, t in excel.RULES.values()}}  # fmt: skip
        if said in plain:
            self.style(**plain[said])
        elif said == "hw":
            self.style(wrap=not self.styles.get((self.active, *self.cell), PLAIN)["wrap"])
        elif said in ("hoi", "hoa"):
            pass
        elif said in forms:
            self.dialog = {"title": forms[said], "typed": "", "keys": [], "from": said}
            if said == "ass":
                self.dialog |= {"head": True, "picks": [None, 0, 0], "open": None}
            elif said.startswith("hl"):
                self.dialog |= {"picks": [0] * (1 + (forms[said] == "중복 값")), "open": None}
        elif said == "hor":
            self.edit = "\0"
        elif said == "hds":
            self.alert("이 시트가 영구적으로 삭제됩니다.")
            self.dialog["yes"] = self.drop_sheet
        elif said == "wff":
            self.freeze = not self.freeze
        elif said == "hlcs":
            self.style(rules=0)
        elif said in ("hldv\n", "hlsv\n"):
            self.style(rules=1)
        elif m := re.fullmatch(r"hfs([\d.]+)\n", said):
            self.style(size=float(m[1]))
        elif m := re.fullmatch(r"ja([wh])([\d.]+)\n", said):
            assert self.picked
            self.picked["size_cm"]["wh".index(m[1])] = float(m[2])
            self.picked["at"] = spread(Area.parse(self.picked["at"]).first, self.picked["size_cm"])
        elif m := re.fullmatch(r"filter:e(.*)\n", said):
            self.filters[self.active][1:] = [self.cell[1], m[1]]
        else:
            self.ribbon = said

    # ── 대화상자 ──

    def choices(self):
        """대화상자의 목록 칸마다 고를 수 있는 것."""
        d, a = self.dialog, self.sel[0]
        if d["title"] == "정렬":
            across = range(a.left, a.right + 1)
            heads = [str(self.raw(self.active, a.top, c) or "") for c in across]
            return [heads if d["head"] else [f"열 {letters(c)}" for c in across], ["셀 값"], ["오름차순", "내림차순"]]
        looks = [f"진한 {c} 텍스트가 있는 채우기" for c in ("빨강", "노랑", "녹색")]
        return [looks] if len(d["picks"]) == 1 else [["중복", "고유"], looks]

    def answer(self, key):
        d = self.dialog
        if d.get("open") is not None:  # 펼친 목록이 키를 받는다. Enter 는 목록만 닫는다
            at, now = d["open"], d["picks"]
            if key == "return":
                d["open"] = None
            else:
                now[at] = {"home": 0, "down": (now[at] or 0) + 1}[key]
        elif key == "escape":
            self.dialog = None
        elif key == "ctrl+a":
            d["all"] = True
        elif key != "return":
            d.setdefault("keys", []).append(key)
            if d["typed"]:
                d.setdefault("fields", []).append(d["typed"])
                d["typed"] = ""
        else:
            self.dialog = None
            if d["typed"]:
                d.setdefault("fields", []).append(d["typed"])
            self.accept(d["title"], d, d.get("fields", []))

    def accept(self, title, d, fields):
        if "yes" in d:
            d["yes"]()
        elif title == "이동":
            parts = re.findall(r"'((?:[^']|'')+)'!([A-Z0-9:]+)", fields[0])
            name = parts[0][0].replace("''", "'")
            self.active = next(s for s in self.sheets if s.lower() == name.lower())
            self.sel = [Area.parse(a) for _, a in parts]
            self.cell = (self.sel[0].top, self.sel[0].left)
        elif title == "셀 서식":
            assert d["keys"][:3] == ["alt+c", "end", "alt+t"]
            self.style(number=fields[-1])
        elif title in ("열 너비", "행 높이"):
            for r, c in self.spots():
                self.widths[self.active, title == "열 너비", c if title == "열 너비" else r] = float(fields[-1])
        elif title == "색":
            assert not [k for k in d["keys"] if k.startswith("alt")]  # 전역 단축키와 겹칠 수 있다
            self.style(**{"fill" if d["from"][1] == "h" else "color": fields[-1]})
        elif title == "이동/복사":
            assert d["keys"] == ["end", "alt+c"]
            name = f"{self.active} (2)"
            self.sheets[name] = dict(self.sheets[self.active])
            self.active = name
        elif title == "선택하여 붙여넣기":
            assert d["keys"] == ["t"]
            self.paste("formats")
        elif title == "차트 종류 변경":
            self.picked["type"] = d["choice"]
        elif title == "데이터 원본 선택":
            parts = re.findall(r"'((?:[^']|'')+)'!([$A-Z0-9:]+)", fields[0])
            self.picked["series"] = series(self, parts[0][0].replace("''", "'"), [Area.parse(a) for _, a in parts])
        elif title == "축 레이블":
            at = re.search(r"'((?:[^']|'')+)'!([$A-Z0-9:]+)", fields[0])
            self.picked["series"] = [
                re.sub(r",[^,]*,", f",{at[1]}!{at[2]},", f, count=1) for f in self.picked["series"]
            ]
            self.dialog = {"title": "데이터 원본 선택", "typed": ""}
        elif title == "정렬":
            assert not d["head"], "첫 줄이 머리글로 남는다"
            self.sort(self.sel[0].left + d["picks"][0], d["picks"][2] == 1)
        elif title == "다른 이름으로 저장":
            self.write_file(fields[-1])
        elif title in [t for _, t in excel.RULES.values()]:
            self.style(rules=self.styles.get((self.active, *self.cell), PLAIN)["rules"] + 1)
            self.last_rule = (title, [f for f in fields], d["picks"][-1])
            operator = {"보다 큼": "greaterThan", "보다 작음": "lessThan", "해당 범위": "between", "같음": "equal"}.get(
                title
            )
            if operator:
                fill, font = [("FFC7CE", "9C0006"), ("FFEB9C", "9C5700"), ("C6EFCE", "006100")][d["picks"][-1]]
                look = {"fill": PatternFill(bgColor=fill), "font": Font(color=font)}
                self.rules.append(
                    (self.active, self.sel[0].address, _Rule(operator, [f.lstrip("=") for f in fields], **look))
                )
        else:
            assert title == "Microsoft Excel", title

    # ── 큰일 ──

    def paste(self, what):
        if self.clip[0] == "chart":
            self.clip[1]["sheet"] = self.active
            self.clip[1]["at"] = spread(self.sel[0], self.clip[1]["size_cm"])
            self.charts.append(self.clip[1])
            self.picked = self.clip[1]
            self.clip = None
            return
        _, sheet, src = self.clip
        dest = self.sel[0]
        rows, columns = max(dest.rows, src.rows), max(dest.columns, src.columns)
        calc = xl_calc.Book({k: dict(v) for k, v in self.sheets.items()}) if what == "values" else None
        for i in range(rows):
            for j in range(columns):
                r, c = src.top + i % src.rows, src.left + j % src.columns
                to = (dest.top + i, dest.left + j)
                if what == "formats":
                    self.styles[self.active, *to] = dict(self.styles.get((sheet, r, c), PLAIN))
                    continue
                v = calc.value(sheet, r, c) if what == "values" else self.raw(sheet, r, c)
                self.put(*to, shifted(v, to[0] - r, to[1] - c))
                if v == "":  # 빈 글을 내는 식의 값은 빈칸이 아니라 길이가 0인 글로 남는다
                    self.sheets[self.active][to] = ""

    def dropped(self):
        """리본에서 펼친 메뉴가 떠 있는지. 진짜에서는 따로 된 창이고 글자를 그 창이 받는다."""
        r = self.ribbon or ""
        return len(r) > 1 and r[0] == "h" and r[:3] != "hfs"

    def shift(self, a, insert):
        by_row = a.columns == COLUMNS
        n, first = (a.rows, a.top) if by_row else (a.columns, a.left)
        out = {}
        for (r, c), v in self.sheets[self.active].items():
            at = r if by_row else c
            if insert:
                at += n if at >= first else 0
            elif at >= first + n:
                at -= n
            elif at >= first:
                continue
            out[(at, c) if by_row else (r, at)] = v
        self.sheets[self.active] = out

    def sort(self, column, down):
        a = self.sel[0]
        rows = [[self.raw(self.active, r, c) for c in range(a.left, a.right + 1)] for r in range(a.top, a.bottom + 1)]
        rows.sort(key=lambda row: xl_calc.rank_of(row[column - a.left]), reverse=down)
        rows.sort(key=lambda row: row[column - a.left] is None)  # 빈칸은 어느 차례로 하든 맨 뒤다
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                self.put(a.top + i, a.left + j, v)
                if v == "":
                    self.sheets[self.active][a.top + i, a.left + j] = ""

    def add_chart(self):
        n = len(self.charts) + 1
        found = {"n": n, "sheet": self.active, "name": f"차트 {n}", "type": "column", "title": "차트 제목", "at": "E5:K20",
                 "size_cm": [12.7, 7.6], "series": series(self, self.active, self.sel)}  # fmt: skip
        self.charts.append(found)
        self.picked = found

    def drop_sheet(self):
        self.sheets.pop(self.active)
        self.active = next(iter(self.sheets))

    def write_file(self, path):
        """진짜처럼 값, 식, 모양, 조건부 서식, 차트가 모두 든 파일을 남긴다. 셈한 값은 넣지 못한다."""
        book = openpyxl.Workbook()
        book.remove(book.active)
        for name, cells in self.sheets.items():
            s = book.create_sheet(name)
            for (r, c), v in cells.items():
                s.cell(r, c, v)
        for (name, r, c), look in self.styles.items():
            if name in self.sheets and look != PLAIN and r <= 2000:
                cell = book[name].cell(r, c)
                cell.number_format = look["number"]
                cell.font = Font(bold=look["bold"], size=look["size"], color=look["color"][1:])
                cell.alignment = Alignment(horizontal=look["align"] or None, wrap_text=look["wrap"])
                if look["fill"]:
                    cell.fill = PatternFill("solid", fgColor=look["fill"][1:])
        for (name, wide, n), size in self.widths.items():
            if name in self.sheets and wide:
                book[name].column_dimensions[letters(n)].width = size
        for name, where, rule in self.rules:
            if name in self.sheets:
                book[name].conditional_formatting.add(where, rule)
        for c in self.charts:
            book[c["sheet"]].add_chart(chart_of(c), Area.parse(c["at"]).first.address)
        book.save(path)
        self.path, self.saved = str(path), True

    def load(self, path):
        """저장된 파일을 연다. 앞에 열려 있던 것은 없어진다."""
        book = openpyxl.load_workbook(path)
        date = lambda v: v.date() if isinstance(v, dt.datetime) and v.time() == dt.time() else v  # noqa: E731
        self.__init__(
            {s.title: {(c.row, c.column): date(c.value) for row in s.iter_rows() for c in row if c.value is not None}
             for s in book.worksheets}, str(path),
        )  # fmt: skip
        for s in book.worksheets:
            for row in s.iter_rows():
                for c in row:
                    if c.has_style:
                        self.styles[s.title, c.row, c.column] = PLAIN | {
                            "number": c.number_format, "bold": bool(c.font.bold), "size": c.font.size or 11.0,
                            "color": f"#{str(c.font.color.rgb)[-6:]}" if c.font.color and c.font.color.type == "rgb" else "#000000",
                            "fill": f"#{str(c.fill.fgColor.rgb)[-6:]}" if c.fill.fill_type else "", "align": c.alignment.horizontal or "",
                        }  # fmt: skip
            for key, d in s.column_dimensions.items():
                if d.customWidth:
                    self.widths[s.title, True, Area.parse(f"{key}1").left] = d.width
            for ranges in s.conditional_formatting:
                self.rules += [(s.title, str(ranges.sqref), rule) for rule in ranges.rules]
            for c in s._charts:
                n = len(self.charts) + 1
                size = [c.width, c.height]
                at = Area(
                    c.anchor._from.row + 1, c.anchor._from.col + 1, c.anchor._from.row + 1, c.anchor._from.col + 1
                )
                kind = {"LineChart": "line", "PieChart": "pie", "DoughnutChart": "doughnut"}.get(
                    type(c).__name__, "column"
                )
                title = "".join(r.t for p in c.title.tx.rich.p for r in p.r or []) if c.title else ""
                parts = [f"=SERIES({x.tx.strRef.f},{(x.cat.numRef or x.cat.strRef).f},{x.val.numRef.f},{i})".replace("'", "")
                         for i, x in enumerate(c.series, 1)]  # fmt: skip
                self.charts.append({"n": n, "sheet": s.title, "name": f"차트 {n}", "type": kind, "title": title,
                                    "at": spread(at, size), "size_cm": size, "series": parts})  # fmt: skip


def spread(first, size):
    """차트가 덮는 자리. 칸의 크기는 어림이다."""
    return Area(first.top, first.left, first.top + round(size[1] / 0.53), first.left + round(size[0] / 3.6)).address


def chart_of(c):
    out = {"line": LineChart, "pie": PieChart, "doughnut": DoughnutChart}.get(c["type"], BarChart)()
    out.title, (out.width, out.height) = c["title"], c["size_cm"]
    for f in c["series"]:
        name, x, y, _ = f.removeprefix("=SERIES(").rstrip(")").split(",")
        part = SeriesFactory(y)
        part.tx, part.cat = SeriesLabel(strRef=StrRef(name)), AxDataSource(strRef=StrRef(x))
        out.series.append(part)
    return out


def shifted(v, down, right):
    """상대 참조를 옮긴 만큼 바꾼다."""
    if not isinstance(v, str) or not v.startswith("="):
        return v

    def one(m):
        if m[1]:
            return m[0]
        c = m[3] if m[2] else letters(xl_calc.col(m[3]) + right)
        r = m[5] if m[4] else str(int(m[5]) + down)
        return f"{m[2]}{c}{m[4]}{r}"

    return re.sub(r"(\"[^\"]*\"|'[^']*'!?)|(\$?)\b([A-Z]{1,3})(\$?)(\d+)\b(?!\()", one, v)


def series(sim, sheet, spots):
    """첫 열이 글이면 항목 이름이고 나머지 열이 계열이다. 첫 열이 수이면 그것도 계열로 그린다(2027-01-02 실제 Excel 에서 본 것)."""
    columns = [Area(a.top, c, a.bottom, c) for a in spots for c in range(a.left, a.right + 1)]
    fixed = lambda a: re.sub(r"([A-Z]+)(\d+)", r"$\1$\2", a.address)  # noqa: E731
    x = columns[0]
    body = lambda a: Area(a.top + 1, a.left, a.bottom, a.right)  # noqa: E731
    name = sheet if re.fullmatch(r"\w+", sheet) else f"'{sheet}'"
    if len(columns) == 1 or all(
        isinstance(sim.raw(sheet, r, x.left), int | float) for r in range(x.top + 1, x.bottom + 1)
    ):
        return [f"=SERIES({name}!{fixed(a.first)},,{name}!{fixed(body(a))},{i})" for i, a in enumerate(columns, 1)]
    return [f"=SERIES({name}!{fixed(a.first)},{name}!{fixed(body(x))},{name}!{fixed(body(a))},{i})"
            for i, a in enumerate(columns[1:], 1)]  # fmt: skip


class SimBook:
    """xl.Book 과 같은 이름으로 답한다. 고치는 중이거나 대화상자가 떠 있으면 진짜처럼 거절한다."""

    def __init__(self, sim):
        self.sim = sim

    def __getattribute__(self, name):
        sim = object.__getattribute__(self, "sim")
        if name != "sim" and (sim.edit is not None or sim.dialog or sim.start_screen):
            raise xl.COMError(-2147418111, "호출이 거절되었습니다", None)
        return object.__getattribute__(self, name)

    @property
    def path(self):
        return self.sim.path

    @property
    def saved(self):
        return self.sim.saved

    @property
    def active(self):
        return self.sim.active

    def sheets(self):
        return list(self.sim.sheets)

    def used(self, sheet):
        cells = self.sim.sheets[sheet]
        if not cells:
            return Area(1, 1, 1, 1)
        rows, columns = [r for r, _ in cells], [c for _, c in cells]
        return Area(min(rows), min(columns), max(rows), max(columns))

    def digest(self):
        return str(hash(repr([(n, sorted(c.items())) for n, c in self.sim.sheets.items()])))

    def values(self, sheet, area):
        calc = self.sim.calc()

        def cell(r, c):
            v = calc.value(sheet, r, c)
            if isinstance(v, xl_calc.Err):
                return v.code
            return v if isinstance(v, dt.date) else xl._plain(v)

        return [[cell(r, c) for c in range(area.left, area.right + 1)] for r in range(area.top, area.bottom + 1)]

    def formulas(self, sheet, area):
        def cell(r, c):
            v = self.sim.raw(sheet, r, c)
            v = xl_calc.serial(v) if isinstance(v, dt.date) else v
            return "" if v is None else f"{v:.15g}" if isinstance(v, float | int) else str(v)

        return [[cell(r, c) for c in range(area.left, area.right + 1)] for r in range(area.top, area.bottom + 1)]

    def texts(self, sheet, area):
        return [[excel.say(v).strip('"') for v in row] for row in self.values(sheet, area)]

    def selection(self):
        return ",".join(a.address for a in self.sim.sel)

    def cell(self):
        r, c = self.sim.cell
        return Area(r, c, r, c).address

    def look(self, sheet, area):
        cells = [
            self.sim.styles.get((sheet, r, c), PLAIN)
            for r in range(area.top, min(area.bottom, 3000) + 1)
            for c in range(area.left, min(area.right, 60) + 1)
        ]
        out = {k: v if all(x[k] == v for x in cells) else None for k, v in cells[0].items()}
        out["width"] = self.sim.widths.get((sheet, True, area.left), 8.38)
        out["height"] = self.sim.widths.get((sheet, False, area.top), 16.5)
        return out

    def shown(self, sheet, area):
        if sheet not in self.sim.filters or not self.sim.filters[sheet][1]:
            return area.rows
        _, column, text = self.sim.filters[sheet]
        line = self.texts(sheet, Area(area.top, column, area.bottom, column))
        return sum(text.lower() in row[0].lower() for row in line)

    def filtered(self, sheet):
        return sheet in self.sim.filters

    def frozen(self):
        return self.sim.freeze

    def charts(self):
        return [{k: v for k, v in c.items() if k != "n"} for c in self.sim.charts]

    def chart_picked(self):
        return self.sim.picked is not None

    def spot(self, sheet, chart, part):
        n = next(c["n"] for c in self.sim.charts if c["name"] == chart)
        return 10, n * 1000 + (part == "title")


class Node(SimpleNamespace):
    def walk(self):
        yield self
        for k in getattr(self, "kids", []):
            yield from k.walk()


class SimUi:
    """uia.Uia 에서 문서 코드가 쓰는 것만."""

    def __init__(self, sim, folder):
        self.sim, self.hand, self.folder = sim, sim, folder
        self.mine = {FRAME: "excel"}
        self.panel = -1

    def windows(self):
        out = [(DIALOG, "excel")] if self.sim.dialog else []
        return [*out, (FRAME, "excel")] if FRAME in self.mine else []

    def belongs(self, hwnd):
        return FRAME if hwnd in (FRAME, DIALOG, MENU) and FRAME in self.mine else 0

    def blocking(self, found):
        return found[0][0] if found and found[0][0] == DIALOG else None

    def on_top(self, hwnd):
        return True

    def tree(self, hwnd):
        d = self.sim.dialog or {}
        kids = [Node(role="label", name=d.get("text", ""), p={"aid": ""}, box=(0, 0, 1, 1))]
        if d.get("title") == "차트 종류 변경":
            kids += [Node(role="row", name=n[-1], p={}, box=(0, 0, 1, 1), kind=k) for k, n in excel.KINDS.items()]
        if d.get("title") in ("셀 서식", "색"):
            kids += [Node(role="tab", name=n, p={"selected": n == "표준"}, box=(0, 0, 1, 1))
                     for n in ("표준", "사용자 지정", "표시 형식")]  # fmt: skip
        if d.get("title") == "색":
            kids.append(Node(role="text", name="16진수(H):", p={}, box=(0, 0, 1, 1)))
        if "head" in d:
            head = Node(
                role="check box", name="내 데이터에 머리글 표시", p={"checked": int(d["head"])}, box=(0, 0, 1, 1)
            )
            kids.append(head)
        if "picks" in d:
            kids += [
                Node(role="combo box", name="", p=self._shown(i), box=(0, 0, 1, 1), kind=i)
                for i in range(len(d["picks"]))
            ]
            kids.append(Node(role="button", name="확인", p={}, box=(0, 0, 1, 1)))
        if d.get("title") == "데이터 원본 선택":
            kids += [Node(role="button", name=n, p={}, box=(0, 0, 1, 1)) for n in ("행/열 전환", "범주 편집", "확인")]
        if d.get("file"):
            kids += [
                Node(role="text", name="파일 이름:", p={"aid": "1001", "content": ""}),
                Node(role="combo box", name="파일 형식:", p={"aid": "", "content": "Excel 통합 문서 (*.xlsx)"}),
                Node(role="button", name="저장(S)", p={"aid": "1", "content": ""}),
            ]
        return Node(role="window", name=d.get("title", ""), p={"aid": "", "content": ""}, kids=kids)

    def file_box(self, node):
        return next((n for n in node.walk() if n.p.get("aid") == "1001"), None)

    def _shown(self, i):
        at = self.sim.dialog["picks"][i]
        return {"aid": "", "content": "" if at is None else self.sim.choices()[i][at]}

    def again(self, node):
        return (
            Node(**{**vars(node), "p": self._shown(node.kind)})
            if node.role == "combo box" and node.kind is not None
            else node
        )

    def text_of(self, node):
        return self.sim.dialog["typed"]

    def press(self, node, times=1):
        self.sim.log.append(("press", node.name))
        if node.role == "row":
            self.sim.dialog["choice"] = node.kind
        if node.role == "check box":
            self.sim.dialog["head"] = not self.sim.dialog["head"]
        if node.role == "combo box":
            self.sim.dialog["open"] = node.kind
        if node.name == "범주 편집":
            self.sim.dialog = {"title": "축 레이블", "typed": ""}
        elif node.name == "확인" and self.sim.dialog["title"] == "데이터 원본 선택":
            self.sim.dialog = None
        elif node.role == "button":
            self.sim.press("return")

    def dodge(self, x, y):
        raise AssertionError("상태 표시창이 차트를 가렸다")


def install(monkeypatch, sim, folder):
    """제어 코드가 가짜 Excel 을 보게 한다. 만든 Excel(제어 코드)을 돌려준다."""
    win = SimpleNamespace(
        foreground=lambda: DIALOG if sim.dialog else MENU if sim.dropped() else FRAME,
        windows=lambda: [FRAME, *([DIALOG] if sim.dialog else [])],
        title=lambda h: (sim.dialog or {}).get("title", "") if h == DIALOG else "통합 문서1 - Excel",
        owner=lambda h: FRAME if h in (DIALOG, MENU) else 0,
        class_name=lambda h: {FRAME: "XLMAIN", MENU: "Net UI Tool Window"}.get(h, "NUIDialog"),
        alive=lambda h: h == FRAME or sim.dialog is not None,
        show=lambda h, state: sim.log.append(("show", state)),
        at_point=lambda x, y: FRAME,
        focused=lambda h: h,
        root=lambda h: h,
        copied=lambda: len(sim.log),
    )
    for module in (excel, paper):
        monkeypatch.setattr(module, "win32", win)
        monkeypatch.setattr(module, "time", sim.clock)
    monkeypatch.setattr(
        excel.xl, "attach", lambda h: None if sim.start_screen or sim.dialog or sim.edit is not None else sim
    )
    monkeypatch.setattr(excel, "Book", SimBook)
    return excel.Excel(SimUi(sim, folder))
