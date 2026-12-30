"""Excel 까지 있는 가짜 PC. 누르는 차례는 진짜 제어 코드(app/host/excel.py)가 정하고, 가짜 Excel(xlsim.py)이 답한다."""

import inspect
from pathlib import Path
from types import SimpleNamespace

from app.host.excel import Excel
from app.host.uia import Fail
from app.tools.ui_driver import UiError
from tests import xlsim
from tests.test_windows import FakePC


class FakeExcel(FakePC):
    def __init__(self, patch=setattr):
        super().__init__()
        self.sim, self.breaks = xlsim.Sim(), ""
        self.driver = xlsim.install(SimpleNamespace(setattr=patch), self.sim, None)

    def begin(self, *, visible, folder):
        super().begin(visible=visible, folder=folder)
        self.driver.ui.folder = Path(folder).resolve()

    async def launch(self, app, extra=None):
        await super().launch(app, extra)
        if app == "excel":
            self.sim.__init__()
        return {}

    def _window(self):
        if self.apps[0] != "excel" or self.saving:
            return super()._window()
        return {
            "application": "Microsoft Excel",
            **{k: v for k, v in self.driver.about(xlsim.FRAME).items() if k != "document"},
        }

    def _elements(self):
        return [] if self.apps[0] == "excel" else super()._elements()

    def _load(self, _app, paths):
        self.apps = ["excel", *(a for a in self.apps if a != "excel")]
        self.sim.load(paths[0])
        return xlsim.FRAME

    async def excel(self, turn, do, **a):
        self.on_act()
        await self.ready()
        if do == "open":
            a["open_app"] = self._load
        inspect.signature(getattr(Excel, do)).bind(None, turn, **a)
        self.log.append((do, a.get("path", "")))
        if do == self.breaks:
            raise UiError("NOT_PASTED", "붙여넣지 못했습니다.", await self.state(turn))
        if "excel" not in self.apps and do != "open":
            raise UiError("NO_DOCUMENT", "열어 둔 통합 문서가 없습니다.", await self.state(turn))
        try:
            out = getattr(self.driver, do)(turn, **a)
        except Fail as e:
            raise UiError(e.code, e.message, await self.state(turn)) from e
        return {**out, "state": await self.state(turn)}
