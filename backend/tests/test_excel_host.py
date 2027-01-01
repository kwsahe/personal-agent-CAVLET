"""Excel 을 다루는 제어 코드. 진짜 Excel 대신 키보드에 답하는 가짜(xlsim.py)를 쓴다. 창을 띄우거나 마우스를 움직이지 않는다."""

import ast
import datetime as dt
import inspect
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.host import excel, uia, xl
from app.host.cells import Area
from app.host.uia import Fail
from tests.xlsim import Sim, SimBook, install

ORDERS = [
    ["번호", "지역", "수량", "단가"],
    ["A1", "서울", 2, 1000],
    ["A2", "부산", 3, 2000],
    ["A3", "서울특별시", 1, 500],
    ["A4", "대전", 5, 300],
]


@pytest.fixture
def sim(tmp_path):
    cells = {(r, c): v for r, row in enumerate(ORDERS, 1) for c, v in enumerate(row, 1)}
    return Sim({"주문": cells, "정리 데이터": {}})


@pytest.fixture
def xls(sim, monkeypatch, tmp_path):
    return install(monkeypatch, sim, tmp_path)


def block(at, values, sheet=None, down=None):
    return {"sheet": sheet, "at": at, "values": values, "fill_down_to": down}


def look(where, sheet=None, **kw):
    none = dict.fromkeys(
        ("number", "bold", "size", "color", "fill", "align", "wrap", "merge", "border", "width", "height")
    )
    return {"sheet": sheet, "range": where, "freeze": False, **none, **kw}


def draw(**kw):
    return {"source_sheet": None, "source": None, "sheet": None, "at": None, "type": None, "title": None,
            "size_cm": None, "delete": False, **kw}  # fmt: skip


# ── 약속 ────────────────────────────────────────────────────


def test_the_automation_object_is_only_read():
    """xl.py 는 Excel 의 속성에 값을 넣지 않고, 무엇을 시키는 메서드도 부르지 않는다."""
    tree = ast.parse(Path(xl.__file__).read_text("utf-8"))
    for node in ast.walk(tree):
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else []
        )
        for t in targets:
            assert not isinstance(t, ast.Subscript | ast.Attribute) or ast.unparse(t) == "self.win", ast.unparse(t)
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    verbs = {"Select", "Activate", "Copy", "Paste", "PasteSpecial", "Insert", "Delete", "Clear", "ClearContents", "Add",
             "Add2", "Save", "SaveAs", "SaveCopyAs", "Close", "Quit", "Calculate", "CalculateFull", "Run", "Open",
             "AutoFill", "FillDown", "Sort", "AutoFilter", "Evaluate", "ExecuteMso", "SendKeys", "Merge", "AutoFit",
             "SetSourceData", "Goto", "Undo", "Find", "Replace"}  # fmt: skip
    assert not called & verbs
    names = {
        n.attr for n in ast.walk(ast.parse(Path(excel.__file__).read_text("utf-8"))) if isinstance(n, ast.Attribute)
    }
    assert not names & (verbs | {"win", "Parent", "Application", "Worksheets"})  # 어댑터는 Book 으로만 읽는다


def test_the_stand_in_answers_the_same_questions():
    real = {n: v for n, v in vars(xl.Book).items() if not n.startswith("_")}
    fake = {n: v for n, v in vars(SimBook).items() if not n.startswith("_")}
    assert real.keys() == fake.keys()
    for n, v in real.items():
        if inspect.isfunction(v):
            assert list(inspect.signature(v).parameters) == list(inspect.signature(fake[n]).parameters), n


# ── 읽기 ────────────────────────────────────────────────────


def test_reading_tells_text_from_numbers(xls, sim):
    sim.sheets["주문"].update({(2, 5): "1,200", (3, 5): dt.date(2026, 1, 5), (4, 5): "2026-13-05", (5, 5): " 서울"})
    got = xls.read(1, [{"sheet": "주문", "range": "D2:E5", "show": "values"}])["cells"][0]
    assert got["rows"] == [
        "| D | E",
        '2 | 1000 | "1,200"',
        "3 | 2000 | 2026-01-05",
        '4 | 500 | "2026-13-05"',
        '5 | 300 | " 서울"',
    ]


def test_the_first_look_lists_sheets_and_charts(xls):
    got = xls.read(1, [])["workbook"]
    assert got == [{"name": "주문", "used": "A1:D5", "charts": []}, {"name": "정리 데이터", "used": "A1", "charts": []}]


def test_a_missing_sheet_names_the_ones_there(xls):
    with pytest.raises(Fail, match="주문, 정리 데이터") as e:
        xls.read(1, [{"sheet": "없음", "range": "A1", "show": "values"}])
    assert e.value.code == "NO_SHEET"


# ── 쓰기 ────────────────────────────────────────────────────


def test_a_formula_is_typed_once_and_filled_down(xls, sim):
    out = xls.write(1, [block("E1", [["매출", "비중"], ["=C2*D2", "=E2/sum(E$2:E$5)"]], "주문", 5)])
    assert sim.sheets["주문"][5, 5] == "=C5*D5" and sim.sheets["주문"][5, 6] == "=E5/SUM(E$2:E$5)"
    assert out["written"][0]["range"] == "E1:F5"
    assert out["written"][0]["rows"][2].startswith("2 | 2000 | 0.2")
    typed = [x for k, x in sim.log if k == "type" and x.startswith("=")]
    assert len(typed) == 2  # 줄마다 치지 않는다


def test_a_suggested_word_does_not_slip_in(xls, sim):
    """위 칸에 ‘서울특별시’가 있으면 ‘서울’만 쳐도 Excel 이 나머지를 채운다."""
    sim.sheets["주문"].pop((2, 2))
    xls.write(1, [block("B6", [["서울"]], "주문")])
    assert sim.sheets["주문"][6, 2] == "서울"


def test_old_cells_are_cleared_first(xls, sim):
    xls.write(1, [block("A2", [["", "광주"]], "주문")])
    assert (2, 1) not in sim.sheets["주문"] and sim.sheets["주문"][2, 2] == "광주"


def test_a_refused_formula_is_put_away_and_told(xls, sim):
    with pytest.raises(Fail, match="이 수식에 문제가 있습니다") as e:
        xls.write(1, [block("A1", [["가", "=SUM(A1:A2", "나"]], "정리 데이터")])
    assert e.value.code == "NOT_ACCEPTED" and "B1" in e.value.message
    assert sim.dialog is None and sim.edit is None  # 다음 일을 할 수 있다
    assert (1, 3) not in sim.sheets["정리 데이터"]


def test_values_excel_changes_are_understood(xls, sim):
    xls.write(1, [block("A1", [["10%", "1,200", "2026-1-5", "'007", "두\n줄"]], "정리 데이터")])
    cells = sim.sheets["정리 데이터"]
    assert cells[1, 1] == 0.1 and cells[1, 2] == 1200 and cells[1, 3] == dt.date(2026, 1, 5) and cells[1, 4] == "007"
    assert cells[1, 5] == "두\n줄"


def test_a_formula_that_went_in_as_text_is_caught(xls, sim, monkeypatch):
    monkeypatch.setattr("tests.xlsim.entered", lambda t: f" {t}")
    with pytest.raises(Fail, match="서식이 텍스트") as e:
        xls.write(1, [block("A1", [["=1+1"]], "정리 데이터")])
    assert e.value.code == "TEXT_MISMATCH"


# ── 모양 ────────────────────────────────────────────────────


def test_looks_are_checked_after_pressing(xls, sim):
    changes = [
        look(
            "A1:D1",
            "주문",
            bold=True,
            fill="#1F4E79",
            color="#FFFFFF",
            align="center",
            size=12,
            border=True,
            freeze=True,
        ),
        look("D:D", "주문", number="#,##0", width=14),
        look("A1:D1", "정리 데이터", merge=True, wrap=True, height=30),
    ]
    assert xls.format(1, changes) == {"formatted": 3}
    head = SimBook(sim).look("주문", Area.parse("A1:D1"))
    assert (head["bold"], head["fill"], head["color"], head["align"], head["size"]) == (
        True,
        "#1F4E79",
        "#FFFFFF",
        "center",
        12,
    )
    assert SimBook(sim).look("주문", Area.parse("D2"))["number"] == "#,##0"
    assert SimBook(sim).look("주문", Area.parse("D1"))["width"] == 14
    assert sim.freeze


def test_a_format_that_looks_like_a_key_is_typed(xls, sim):
    """‘@’는 텍스트 표시 형식이다. 어댑터가 쓰는 키 이름과 섞이면 안 된다."""
    xls.format(1, [look("A2", "주문", number="@")])
    assert sim.styles["주문", 2, 1]["number"] == "@"
    xls.condition(1, "주문", "B2:B5", "contains", ["@tab"], "red")
    assert sim.last_rule[1] == ["@tab"]


def test_a_mixed_bold_ends_up_bold(xls, sim):
    sim.styles["주문", 1, 1] = {**excel_plain(), "bold": True}
    xls.format(1, [look("A1:D1", "주문", bold=True)])
    assert SimBook(sim).look("주문", Area.parse("A1:D1"))["bold"] is True


def excel_plain():
    from tests.xlsim import PLAIN

    return dict(PLAIN)


def test_what_is_already_right_is_not_pressed(xls, sim):
    xls.format(1, [look("A1", "주문", bold=False, fill="")])
    assert ("key", "ctrl+b") not in sim.log and ("key", "alt+h") not in sim.log


# ── 시트, 줄, 복사, 정렬 ──────────────────────────────────────


def test_sheets_come_and_go(xls, sim):
    assert xls.sheet(1, "add", "정리 데이터", "요약")["sheets"] == ["주문", "요약", "정리 데이터"]
    assert xls.sheet(1, "copy", "주문", "주문 사본")["sheets"][-1] == "주문 사본"
    assert xls.sheet(1, "rename", "요약", "Dashboard")["sheet"] == "Dashboard"
    assert "주문 사본" not in xls.sheet(1, "delete", "주문 사본", None)["sheets"]
    with pytest.raises(Fail) as e:
        xls.sheet(1, "add", None, "dashboard")
    assert e.value.code == "NAME_TAKEN"


def test_whole_rows_move(xls, sim):
    xls.lines(1, "주문", "3:4", "insert")
    assert sim.sheets["주문"][5, 1] == "A2" and (3, 1) not in sim.sheets["주문"]
    xls.lines(1, "주문", "3:4", "delete")
    assert sim.sheets["주문"][3, 1] == "A2"


def test_a_deleted_row_is_done_even_when_the_formula_below_changes(xls, sim):
    """위 줄을 참조하는 식은 줄을 지우면 값이 달라진다. 지우지 못했다고 하면 모델이 한 줄을 더 지운다."""
    xls.write(1, [block("E2", [["=C2*D2"]], "주문", 5)])
    xls.lines(1, "주문", "3:3", "delete")
    assert [sim.sheets["주문"].get((r, 1)) for r in range(2, 6)] == ["A1", "A3", "A4", None]


def test_copying_moves_relative_references(xls, sim):
    xls.write(1, [block("E2", [["=C2*D2"]], "주문")])
    out = xls.copy(1, {"sheet": "주문", "range": "E2"}, {"sheet": "주문", "range": "E3:E5"}, "all")
    assert sim.sheets["주문"][5, 5] == "=C5*D5" and out["range"] == "E3:E5"
    xls.copy(1, {"sheet": "주문", "range": "E2:E5"}, {"sheet": "정리 데이터", "range": "A1"}, "values")
    assert sim.sheets["정리 데이터"][2, 1] == 6000
    assert sim.clip is None  # 복사한 자리의 점선을 남기지 않는다


def test_sorting_by_two_keys(xls, sim):
    xls.sort(1, "주문", "A2:D5", [{"column": "B", "descending": False}, {"column": "D", "descending": True}])
    assert [sim.sheets["주문"][r, 1] for r in range(2, 6)] == ["A4", "A2", "A1", "A3"]


def test_filtering_and_clearing(xls, sim):
    assert xls.filter(1, "주문", "A1:D5", "B", "서울") == {"sheet": "주문", "shown_rows": 2, "all_rows": 4}
    assert xls.filter(1, "주문", "A1:D5", "B", None)["shown_rows"] == 4


def test_a_whole_column_means_the_rows_in_use(xls, sim, monkeypatch):
    """A:D 라고 해도 백만 줄을 하나씩 묻지 않는다."""
    asked = []
    book = type(xls._book()[1])
    was = book.shown
    monkeypatch.setattr(book, "shown", lambda self, sheet, area: asked.append(area.rows) or was(self, sheet, area))
    assert xls.filter(1, "주문", "A:D", "B", "서울") == {"sheet": "주문", "shown_rows": 2, "all_rows": 4}
    xls.sort(1, "주문", "A2:D1048576", [{"column": "D", "descending": False}])
    assert set(asked) == {4} and sim.sheets["주문"][2, 1] == "A4"


# ── 조건부 서식과 차트 ─────────────────────────────────────────


def test_a_rule_with_a_value_and_a_colour(xls, sim):
    assert xls.condition(1, "주문", "D2:D5", "less", ["=$D$2"], "green")["rules"] == 1
    assert sim.last_rule == ("보다 작음", ["=$D$2"], 2)
    assert xls.condition(1, "주문", "D2:D5", "between", ["1", "5"], "red")["rules"] == 2
    assert sim.last_rule == ("해당 범위", ["1", "5"], 0)
    assert xls.condition(1, "주문", "D2:D5", "clear", [], "red")["rules"] == 0


def test_a_chart_is_made_placed_and_named(xls, sim):
    want = draw(source_sheet="주문", source="B1:B5,D1:D5", sheet="정리 데이터", at="B3", type="line",
                title="지역별 단가", size_cm=[16, 8])  # fmt: skip
    got = xls.chart(1, None, want)["chart"]
    assert (got["sheet"], got["type"], got["title"], got["size_cm"]) == ("정리 데이터", "line", "지역별 단가", [16, 8])
    assert got["series"] == ["=SERIES(주문!$D$1,주문!$B$2:$B$5,주문!$D$2:$D$5,1)"]
    xls.chart(1, got["name"], draw(sheet="정리 데이터", source_sheet="주문", source="B1:C3"))
    assert "$C$2:$C$3" in sim.charts[0]["series"][0] and sim.charts[0]["type"] == "line"
    assert xls.chart(1, got["name"], draw(sheet="정리 데이터", delete=True))["charts"] == []


def test_numbers_in_the_first_column_name_the_points_too(xls, sim):
    """달(1~12)이나 해처럼 수로 된 첫 열을 Excel 은 계열로 그린다. 도구의 약속대로 항목 이름이 되어야 한다."""
    sim.sheets["주문"] = {(r, c): v for r, row in enumerate([["월", "매출", "목표"], [1, 50, 40], [2, 70, 60], [3, 65, 60]], 1)
                         for c, v in enumerate(row, 1)}  # fmt: skip
    want = draw(source_sheet="주문", source="A1:C4", sheet="정리 데이터", at="B3", type="column", title="매출과 목표")
    got = xls.chart(1, None, want)["chart"]
    both = ["=SERIES(주문!$B$1,주문!$A$2:$A$4,주문!$B$2:$B$4,1)", "=SERIES(주문!$C$1,주문!$A$2:$A$4,주문!$C$2:$C$4,2)"]
    assert got["series"] == both and got["title"] == "매출과 목표"
    out = xls.chart(1, got["name"], draw(sheet="정리 데이터", source_sheet="주문", source="A1:A3,C1:C3"))["chart"]
    assert out["series"] == ["=SERIES(주문!$C$1,주문!$A$2:$A$3,주문!$C$2:$C$3,1)"]


def test_a_chart_without_a_title_says_what_to_do(xls, sim):
    want = draw(source_sheet="주문", source="B1:B5,D1:D5", sheet="정리 데이터", at="B3", type="line")
    name = xls.chart(1, None, want)["chart"]["name"]
    sim.charts[0]["title"] = ""
    with pytest.raises(Fail, match="새로 만들") as e:
        xls.chart(1, name, draw(sheet="정리 데이터", title="지역별 단가", type="column"))
    assert e.value.code == "NO_TITLE" and sim.charts[0]["type"] == "line"  # 반만 고치지 않는다


def test_a_missing_chart_names_the_ones_there(xls):
    with pytest.raises(Fail, match="있는 차트: 없음"):
        xls.chart(1, "차트 9", draw(sheet="주문"))


# ── 저장과 창 ────────────────────────────────────────────────


def test_saving_and_saving_again(xls, sim, tmp_path):
    path = tmp_path / "보고서.xlsx"
    assert xls.save(1, str(path), False) == {"saved": "보고서.xlsx"}
    assert path.is_file() and sim.saved
    xls.write(1, [block("A1", [["제목"]], "정리 데이터")])
    xls.save(1, str(path), True)
    assert sim.saved
    with pytest.raises(Fail) as e:
        xls.save(1, str(tmp_path / "다른.xlsx"), True)
    assert e.value.code == "OTHER_FILE"


def test_a_file_outside_the_folder_is_not_touched(xls, sim, tmp_path):
    sim.path = str(tmp_path.parent / "사용자.xlsx")
    with pytest.raises(Fail) as e:
        xls.read(1, [])
    assert e.value.code == "OUTSIDE_WORK_FOLDER"
    assert xls.about(100) == {"title": "시험 폴더 밖의 문서", "note": "시험 폴더 밖이라 읽지 않습니다."}


def test_an_open_question_must_be_answered_first(xls, sim):
    sim.alert("저장할까요?")
    with pytest.raises(Fail) as e:
        xls.write(1, [block("A1", [["가"]])])
    assert e.value.code == "BLOCKED_BY_DIALOG"


def test_a_cell_left_half_typed_is_let_go(xls, sim):
    sim.type("쓰다 만")
    xls.read(1, [])
    assert sim.edit is None


def test_starting_passes_the_welcome_screen(xls, sim):
    xls.ui.mine.clear()
    sim.sheets, sim.start_screen = {"Sheet1": {}}, True
    started = []

    def open_app(app, extra):
        started.append((app, *extra))
        return 100

    monkey = excel.win32.windows
    excel.win32.windows = lambda: []
    try:
        xls.new(open_app)
    finally:
        excel.win32.windows = monkey
    assert started == [("excel", "/e")] and not sim.start_screen and ("show", "maximize") in sim.log


def test_someone_elses_excel_stops_the_start(xls, sim):
    xls.ui.mine.clear()
    with pytest.raises(Fail) as e:
        xls.new(lambda *_: 0)
    assert e.value.code == "EXCEL_OPEN"


@pytest.mark.parametrize(
    ("typed", "formula", "value", "ok"),
    [
        ("1-5", "46027", dt.date(2026, 1, 5), False),  # 글로 쓴 것을 Excel 이 날짜로 바꿨다
        ("2026.1.5", "46027", dt.date(2026, 1, 5), True),
        ("2026-01-05 09:30", "46027.4", dt.datetime(2026, 1, 5, 9, 30), True),
        ("TRUE", "TRUE", True, True),
        ("=a1+1", "=A1+1", "#REF!", True),  # 틀린 식도 식으로 들어간 것이다. 값은 모델이 본다
        ("서울", "서울특별시", "서울특별시", False),
        ("1.10", "1.1", 1.1, True),
    ],
)
def test_what_counts_as_typed_right(typed, formula, value, ok):
    assert excel.same(typed, formula, value) is ok


def test_a_number_is_not_completed_from_the_words_above(xls, sim):
    """위에 ‘2026년 실적’이 있으면 2 를 쳐도 Excel 이 나머지를 채운다. 모의 시험에서 순위표의 2 가 제목으로 바뀌어 알게 됐다."""
    xls.write(1, [block("A1", [["2026년 실적"], ["2"], ["20"]], "정리 데이터")])
    assert [row[0] for row in SimBook(sim).values("정리 데이터", Area(2, 1, 3, 1))] == [2, 20]


def test_an_error_among_many_cells_is_asked_again_alone():
    """여러 칸을 함께 읽은 오류는 한 줄이 같은 개체를 나눠 써서 내용을 믿을 수 없다(실제 Excel 에서 죽었던 일)."""

    def error(code):
        v = xl.VARIANT()
        v.vt, v._.VT_I4 = 10, code
        return v

    shared, alone = error(0), {(1, 2): error(-2146826259), (2, 1): error(-2146826246)}
    cells = NS(Value=lambda: (("가", shared), (shared, 3.0)), Item=lambda i, j: NS(Value=lambda: alone[i, j]))
    book = xl.Book(NS(Parent=NS(Worksheets=NS(Item=lambda _: NS(Range=lambda _: cells)))))
    assert book.values("자료", Area(1, 1, 2, 2)) == [["가", "#NAME?"], ["#N/A", 3]]


def test_a_dialog_under_the_hidden_window_of_excel_is_ours(monkeypatch):
    """Excel 의 어떤 창은 문서 창이 아니라 같은 프로세스의 숨은 창에 딸려 뜬다(실제 Excel 에서 본 것)."""
    ours, hidden, dialog, theirs, other, their_dialog = range(1, 7)
    process = {ours: 10, hidden: 10, dialog: 10, theirs: 20, other: 20, their_dialog: 20}
    fake = NS(
        owner=lambda h: {dialog: hidden, their_dialog: other}.get(h, 0), process_of=process.get,
        class_name=lambda h: "NUIDialog" if h in (dialog, their_dialog) else "XLMAIN",
        visible=lambda h: h not in (hidden, other),
    )  # fmt: skip
    monkeypatch.setattr(uia, "win32", fake)
    ui = NS(mine={ours: "excel"})
    assert [uia.Uia.belongs(ui, h) for h in (ours, dialog, theirs, their_dialog, 0)] == [ours, ours, 0, 0, 0]


def test_tooltips_and_small_buttons_are_not_read(monkeypatch):
    """풍선 도움말에는 사용자의 최근 문서 경로가 나온다(실제 Excel 에서 본 것). 모델에게 갈 목록에 넣지 않는다."""
    frame, tooltip, button, asking = range(1, 5)
    monkeypatch.setattr(uia, "win32", NS(
        owner=lambda h: 0 if h == frame else frame if h != asking else 9, alive=lambda h: True, enabled=lambda h: h != 9,
        class_name={frame: "XLMAIN", tooltip: "Net UI Tool Window", button: "NUIDialog", asking: "NUIDialog", 9: "XLMAIN"}.get,
        windows=lambda: [asking, tooltip, button, frame], visible=lambda h: h != 9, process_of=lambda h: 10,
    ))  # fmt: skip
    ui = uia.Uia.__new__(uia.Uia)
    ui.mine = {frame: "excel"}
    assert ui.windows() == [(asking, "excel"), (frame, "excel")]
