import importlib

import pytest

import config


@pytest.fixture(autouse=True)
def _reload_config_after_test():
    yield
    # importlib.reload(config) below mutates the shared config module in
    # place; monkeypatch only restores the env var, not the reloaded
    # module, so reload once more here to restore config's pre-test state
    # for tests that run later in the same session.
    importlib.reload(config)


def test_playfab_custom_id_defaults_to_empty_string(monkeypatch):
    monkeypatch.delenv("PLAYFAB_CUSTOM_ID", raising=False)
    importlib.reload(config)
    assert config.PLAYFAB_CUSTOM_ID == ""


def test_playfab_custom_id_reads_from_environment(monkeypatch):
    monkeypatch.setenv("PLAYFAB_CUSTOM_ID", "test-custom-id-value")
    importlib.reload(config)
    assert config.PLAYFAB_CUSTOM_ID == "test-custom-id-value"
