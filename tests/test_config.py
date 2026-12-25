import pytest

from agent_app.config import ConfigurationError, load_settings


def test_missing_key_has_an_actionable_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("agent_app.config.load_dotenv", lambda: None)
    with pytest.raises(ConfigurationError, match="Set GEMINI_API_KEY"):
        load_settings()


def test_settings_repr_does_not_include_credentials(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mock-secret-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:mock-db-secret@localhost/agent")
    assert "mock-secret" not in repr(load_settings())
    assert "mock-db-secret" not in repr(load_settings())


def test_context_cap_defaults_to_about_100k_tokens(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("AGENT_CONTEXT_BYTES", raising=False)
    monkeypatch.setattr("agent_app.config.load_dotenv", lambda: None)
    assert load_settings().context_bytes == 400_000
