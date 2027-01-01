"""저장된 통합 문서(.xlsx)를 Excel 없이 읽는다. 읽기만 한다. 저장이 제대로 됐는지 확인하는 데 쓴다."""

import zipfile
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]


class NotXlsx(ValueError):
    """통합 문서가 아니거나 깨졌다."""


def read(path: Path, *, values: bool = False) -> Any:
    """values 이면 식 대신 Excel 이 마지막으로 계산해 둔 값을 읽는다."""
    try:
        return openpyxl.load_workbook(path, data_only=values)
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError) as e:
        raise NotXlsx(f"통합 문서(XLSX)로 읽지 못했습니다: {type(e).__name__}") from e


def summary(path: Path) -> dict[str, Any]:
    """모델과 완료 점검에 알려 줄 만큼만. 값이 맞는지는 말하지 않는다."""
    book = read(path)
    sheets = []
    for s in book.worksheets:
        formulas = sum(c.data_type == "f" for row in s.iter_rows() for c in row)
        sheets.append({"name": s.title, "range": s.dimensions, "formulas": formulas, "charts": len(s._charts)})
    return {"sheets": sheets}
