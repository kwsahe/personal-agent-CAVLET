"""한글 문서를 읽는 두 길. 열려 있는 문서(host/hwp.py)와 저장된 파일(tools/hwpx.py)은 서로의 코드를 쓰지 않는다.

여기의 문서는 시험용으로 지어낸 것이다. 실제 한글이 저장한 파일은 demo/youtube/hancom/validate.py 가 본다.
"""

import zipfile

import pytest

from app.host import hwp
from app.tools import hwpx

# ── 열려 있는 문서 ───────────────────────────────────────────

HEAD = """<HEAD><DOCSUMMARY><TITLE>t</TITLE><AUTHOR>계정이름</AUTHOR></DOCSUMMARY><MAPPINGTABLE><CHARSHAPELIST>
<CHARSHAPE Height="1000" Id="0"/><CHARSHAPE Height="2000" Id="1"><BOLD/></CHARSHAPE></CHARSHAPELIST><PARASHAPELIST>
<PARASHAPE Align="Justify" Id="0"/><PARASHAPE Align="Center" Id="1"/><PARASHAPE Align="Right" Id="2"/>
</PARASHAPELIST></MAPPINGTABLE></HEAD>"""


def cell(row, col, text, para=0):
    p = f'<P ParaShape="{para}"><TEXT CharShape="0"><CHAR>{text}</CHAR></TEXT></P>'
    return f'<CELL ColAddr="{col}" RowAddr="{row}"><PARALIST>{p}</PARALIST></CELL>'


def document(*paras):
    body = "".join(paras)
    start = '<?xml version="1.0" encoding="UTF-16" standalone="no" ?>'
    return f'{start}<HWPML Version="2.91">{HEAD}<BODY><SECTION Id="0">{body}</SECTION></BODY></HWPML>'


TITLE = '<P ParaShape="1"><TEXT CharShape="1"><SECDEF><PAGEDEF/></SECDEF><COLDEF/><CHAR>큰 제목</CHAR></TEXT></P>'
MIXED = '<P ParaShape="0"><TEXT CharShape="0"><CHAR>앞 😀<TAB/>뒤</CHAR></TEXT><TEXT CharShape="1"><CHAR>굵게</CHAR></TEXT></P>'
TABLE = (
    '<P ParaShape="0"><TEXT CharShape="0"><TABLE ColCount="2" RowCount="2">'
    f"<ROW>{cell(0, 0, '이름')}{cell(0, 1, '값')}</ROW><ROW>{cell(1, 0, '가')}{cell(1, 1, '1,000', 2)}</ROW>"
    "</TABLE><CHAR/></TEXT></P>"
)
EMPTY = '<P ParaShape="0"><TEXT CharShape="0"/></P>'


def test_an_open_document_is_read_with_its_format():
    title, mixed, table, empty = hwp.parse(document(TITLE, MIXED, TABLE, EMPTY))
    assert (title.text, title.size, title.bold, title.align) == ("큰 제목", 20, True, "center")
    assert (mixed.text, mixed.size, mixed.bold) == ("앞 😀\t뒤굵게", 10, False)  # 일부만 굵으면 굵은 문단이 아니다
    assert table.text == "" and (table.table.rows, table.table.columns) == (2, 2)
    assert table.table.grid() == [["이름", "값"], ["가", "1,000"]]
    assert table.table.cells[1, 1].paras[0].align == "right"
    assert [table.table.cells[k].order for k in ((0, 0), (0, 1), (1, 0), (1, 1))] == [0, 1, 2, 3]
    assert (empty.text, empty.table) == ("", None)


def test_positions_count_like_hancom_does():
    """고를 글의 자리는 한글이 세는 대로여야 한다. 문서 설정과 탭은 8칸, 글자는 UTF-16 단위다."""
    title, mixed = hwp.parse(document(TITLE, MIXED))
    assert title.at == [16, 17, 18, 19] and title.end == 20
    assert mixed.at == [0, 1, 2, 4, 12, 13, 14] and mixed.end == 15
    assert mixed.span("뒤굵") == (12, 14)
    assert mixed.span("없는 글") is None
    twice = hwp.Para(text="가나가", at=[0, 1, 2], end=3)
    assert twice.span("가") is None  # 두 번 나오면 어느 것인지 알 수 없다


def test_the_outline_for_the_model_has_numbers_and_no_account_name():
    out = hwp.outline(hwp.parse(document(TITLE, MIXED, TABLE, EMPTY)))
    assert out[0] == {"id": "p1", "text": "큰 제목", "size": 20, "bold": True, "align": "center"}
    assert out[2] == {"id": "p3", "table": "t1", "cells": {"t1r1": ["이름", "값"], "t1r2": ["가", "1,000"]}}
    assert out[3] == {"id": "p4", "text": ""}
    assert "계정이름" not in str(out)
    long = hwp.outline([hwp.Para(text="가" * 300, at=[*range(300)], end=300)], limit=50)[0]
    assert long["text"] == "가" * 50 and long["text_length"] == 300


# ── 저장된 파일 ──────────────────────────────────────────────

NS = (
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"'
)
HEADER = f"""<hh:head {NS}><hh:refList><hh:borderFills><hh:borderFill id="1"/><hh:borderFill id="2"><hc:fillBrush>
<hc:winBrush faceColor="#E5E5E5"/></hc:fillBrush></hh:borderFill></hh:borderFills><hh:charProperties>
<hh:charPr id="0" height="1000"/><hh:charPr id="1" height="2000"><hh:bold/></hh:charPr></hh:charProperties>
<hh:paraProperties><hh:paraPr id="0"><hh:align horizontal="JUSTIFY"/></hh:paraPr>
<hh:paraPr id="1"><hh:align horizontal="CENTER"/></hh:paraPr></hh:paraProperties></hh:refList></hh:head>"""


def hp(text, char=0, para=0):
    return f'<hp:p paraPrIDRef="{para}"><hp:run charPrIDRef="{char}"><hp:t>{text}</hp:t></hp:run></hp:p>'


def tc(row, col, text, fill=1, char=0, para=0):
    return (
        f'<hp:tc borderFillIDRef="{fill}"><hp:subList>{hp(text, char, para)}</hp:subList>'
        f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>'
    )


SECTION = (
    f'<hs:sec {NS}><hp:p paraPrIDRef="1"><hp:run charPrIDRef="1"><hp:secPr><hp:pagePr landscape="WIDELY" '
    'width="59528" height="84186"><hp:margin left="8504" right="8504"/></hp:pagePr></hp:secPr></hp:run>'
    '<hp:run charPrIDRef="1"><hp:t>큰 제목</hp:t></hp:run></hp:p>'
    + hp("첫 문단<hp:tab/>끝")
    + '<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:tbl rowCnt="2" colCnt="2">'
    '<hp:sz width="42000" height="2000"/>'
    f"<hp:tr>{tc(0, 0, '이름', 2, 1, 1)}{tc(0, 1, '값', 2, 1, 1)}</hp:tr><hp:tr>{tc(1, 0, '가')}{tc(1, 1, '1,000')}</hp:tr>"
    "</hp:tbl></hp:run></hp:p></hs:sec>"
)
CONTENT = (
    '<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:metadata><opf:meta name="creator" '
    'content="text">계정이름</opf:meta></opf:metadata></opf:package>'
)


def write_hwpx(path, section=SECTION, mimetype="application/hwp+zip", skip=()):
    parts = {
        "mimetype": mimetype,
        "version.xml": "<v/>",
        "Contents/content.hpf": CONTENT,
        "Contents/header.xml": HEADER,
        "Contents/section0.xml": section,
    }
    with zipfile.ZipFile(path, "w") as z:
        for name, text in parts.items():
            if name not in skip:
                z.writestr(name, text)
    return path


def test_a_saved_file_is_read_without_hancom(tmp_path):
    path = write_hwpx(tmp_path / "a.hwpx")
    before = path.read_bytes()
    d = hwpx.read(path)
    assert path.read_bytes() == before  # 읽기만 한다
    assert [(p.text, p.size, p.bold, p.align) for p in d.paragraphs[:2]] == [
        ("큰 제목", 20, True, "center"),
        ("첫 문단\t끝", 10, False, "justify"),
    ]
    assert (d.width_mm, d.height_mm) == (210, 297) and d.creator == "계정이름"
    t = d.tables[0]
    assert (t.rows, t.columns, t.grid()) == (2, 2, [["이름", "값"], ["가", "1,000"]])
    assert t.cells[0, 0].fill == "#E5E5E5" and t.cells[1, 1].fill is None
    assert t.width_mm == 148 and d.text_width_mm == 150
    assert hwpx.summary(path) == {
        "paragraphs": 2, "characters": 10, "tables": [{"rows": 2, "columns": 2}],
        "largest": {"text": "큰 제목", "size": 20, "bold": True, "align": "center"},
    }  # fmt: skip


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"mimetype": "application/zip"}, "한글 문서"),
        ({"skip": ("Contents/section0.xml",)}, "본문"),
        ({"section": "<hs:sec"}, "XML"),
        ({"section": '<!DOCTYPE a [<!ENTITY b "c">]>' + SECTION}, "XML"),
    ],
)
def test_a_broken_file_is_not_a_document(tmp_path, kw, why):
    with pytest.raises(hwpx.NotHwpx, match=why):
        hwpx.read(write_hwpx(tmp_path / "a.hwpx", **kw))


def test_a_text_file_with_the_right_name_is_not_a_document(tmp_path):
    path = tmp_path / "a.hwpx"
    path.write_text("표인 척하는 글 | 1 | 2 |", "utf-8")
    with pytest.raises(hwpx.NotHwpx):
        hwpx.read(path)


def test_a_file_that_unpacks_too_big_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(hwpx, "MAX_PART", 100)
    with pytest.raises(hwpx.NotHwpx, match="너무 큽니다"):
        hwpx.read(write_hwpx(tmp_path / "a.hwpx"))
