import os

import pytest

os.environ["APP_ENV"] = "test"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """시험마다 새 DB·작업 폴더를 쓰고, 개발자의 .env 와 키는 절대 읽지 않는다."""
    from app.core.config import Config, get_config

    monkeypatch.setitem(Config.model_config, "env_file", None)
    for name in ("ANTHROPIC_API_KEY", "EXAONE_API_KEY", "MODEL_PROVIDER", "USAGE_MODE"):
        monkeypatch.delenv(name, raising=False)
    for k, v in {
        "DATA_DIR": tmp_path / "data",
        "WORKSPACE_DIR": tmp_path / "ws",
        "BUDGET_HIGHWATER_FILE": tmp_path / "home" / "hw",
        "ENABLE_BROWSER": "true",
        "ENABLE_COMPUTER_USE": "true",
    }.items():
        monkeypatch.setenv(k, str(v))
    get_config.cache_clear()
    from app.db import session
    from app.db.migrate import upgrade

    upgrade()
    yield get_config()
    for engine in session._engines.values():
        engine.dispose()
    session._engines.clear()
    get_config.cache_clear()


@pytest.fixture
def site(monkeypatch, env):
    from app.core.config import get_config
    from tests.site import Site

    s = Site()
    monkeypatch.setenv("BROWSER_TEST_HOSTS", f'["{s.host}"]')
    get_config.cache_clear()
    yield s
    s.close()
