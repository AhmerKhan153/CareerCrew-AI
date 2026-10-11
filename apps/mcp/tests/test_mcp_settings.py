import pytest

from careercrew_mcp.settings import load_settings


def test_defaults_match_the_local_stack() -> None:
    settings = load_settings({})

    assert settings.allowed_hosts == ()
    assert settings.dapr_base_url == "http://127.0.0.1:3500"
    assert settings.secrets == "secrets"
    assert (settings.model_provider, settings.model_base_url) == (
        "ollama",
        "http://localhost:11434/v1",
    )
    assert settings.embedding_model == "nomic-embed-text"
    assert settings.model_timeout_seconds == 300.0
    assert (settings.documentdb_database, settings.documentdb_uri_secret) == (
        "careercrew",
        "documentdb-uri",
    )


def test_every_setting_comes_from_the_environment() -> None:
    settings = load_settings(
        {
            "MCP_ALLOWED_HOSTS": "tools.example.com, mcp.internal ,",
            "DAPR_HTTP_PORT": "3502",
            "DAPR_SECRETS": "vault",
            "MODEL_PROVIDER": "foundry",
            "MODEL_BASE_URL": "https://models.test/v1",
            "MODEL_EMBEDDING": "text-embedding-3-small",
            "MODEL_TIMEOUT_SECONDS": "30",
            "DOCUMENTDB_DATABASE": "other",
            "DOCUMENTDB_URI_SECRET": "other-uri",
        }
    )

    assert settings.allowed_hosts == ("tools.example.com", "mcp.internal")
    assert settings.dapr_base_url == "http://127.0.0.1:3502"
    assert settings.secrets == "vault"
    assert (settings.model_provider, settings.model_base_url) == (
        "foundry",
        "https://models.test/v1",
    )
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.model_timeout_seconds == 30.0
    assert (settings.documentdb_database, settings.documentdb_uri_secret) == ("other", "other-uri")


@pytest.mark.parametrize("value", ["0", "-1", "soon", "nan", "inf"])
def test_a_timeout_that_is_not_a_positive_number_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="MODEL_TIMEOUT_SECONDS"):
        load_settings({"MODEL_TIMEOUT_SECONDS": value})
