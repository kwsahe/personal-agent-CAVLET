"""시험 기록과 영상을 지키는 목록(demo/keep.py). 실제 기록은 건드리지 않는다."""

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("keep", Path(__file__).resolve().parents[2] / "demo/keep.py")
keep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keep)


@pytest.fixture
def home(tmp_path, monkeypatch):
    tmp_path = tmp_path / "home"  # 시험마다 만드는 임시 자료 폴더와 겹치지 않게
    for name, text in (("logs/a.json", "1"), ("logs/b.json", "22"), ("film/v1.mp4", "333")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    (tmp_path / "data").mkdir()
    with sqlite3.connect(tmp_path / "data/agent.db") as db:
        db.execute(
            "create table model_calls(id,task_id,provider,model,billable,status,reserved_micro,actual_micro,usage,latency_ms,created_at)"
        )
        db.execute("create table budget_ledger(id,amount)")
        db.execute("insert into budget_ledger values(1,515309)")
    monkeypatch.setattr(keep, "ROOT", tmp_path)
    monkeypatch.setattr(keep, "WHERE", tmp_path)
    monkeypatch.setattr(keep, "KEPT", ("logs", "film"))
    return tmp_path


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["keep.py", *args])
    return keep.main()


def test_what_was_kept_is_told_when_it_changes_or_goes(home, monkeypatch, capsys):
    assert run(monkeypatch, "save", "one") == 0 and run(monkeypatch, "check", "one") == 0
    (home / "logs/new.json").write_text("새로 생긴 것은 괜찮다")
    assert run(monkeypatch, "check", "one") == 0
    (home / "logs/a.json").write_text("2")  # 크기는 같고 내용만 다르다
    (home / "film/v1.mp4").unlink()
    capsys.readouterr()
    assert run(monkeypatch, "check", "one") == 1
    assert capsys.readouterr().out.split("\n")[:2] == ["사라짐: film/v1.mp4", "달라짐: logs/a.json"]


def test_a_list_is_never_written_over(home, monkeypatch):
    run(monkeypatch, "save", "one")
    with pytest.raises(SystemExit, match="이미 있습니다"):
        run(monkeypatch, "save", "one")


def test_the_ledger_is_only_read(home, monkeypatch):
    before = (home / "data/agent.db").read_bytes()
    assert keep.ledger(home / "data/agent.db")["ledger"] == [{"id": 1, "amount": 515309}]
    assert (home / "data/agent.db").read_bytes() == before
