import pytest

from careercrew_worker.settings import load_settings


def test_defaults_match_the_local_stack() -> None:
    settings = load_settings({})
    assert settings.dapr_base_url == "http://127.0.0.1:3500"
    assert settings.pubsub == "jobs"
    assert settings.jobs_topic == "runs"
    assert settings.statestore == "statestore"
    assert settings.model_provider == "ollama"
    assert settings.model_base_url == "http://localhost:11434/v1"
    assert settings.model == "qwen3:4b"
    assert settings.model_reasoning_effort is None
    assert settings.safety_model == "careercrew-guard"
    assert settings.model_timeout_seconds == 300.0


def test_values_come_from_the_environment() -> None:
    settings = load_settings(
        {
            "DAPR_HTTP_PORT": "3601",
            "DAPR_PUBSUB": "queue",
            "JOBS_TOPIC": "t",
            "DAPR_STATESTORE": "state",
            "MODEL_PROVIDER": "foundry",
            "MODEL_BASE_URL": "https://gateway.test/v1",
            "MODEL_READER": "gpt-5.4-nano",
            "MODEL_REASONING_EFFORT": " low ",
            "MODEL_SAFETY": "guard",
            "MODEL_TIMEOUT_SECONDS": "30",
        }
    )
    assert settings.dapr_base_url == "http://127.0.0.1:3601"
    assert settings.pubsub == "queue"
    assert settings.jobs_topic == "t"
    assert settings.statestore == "state"
    assert settings.model_provider == "foundry"
    assert settings.model_base_url == "https://gateway.test/v1"
    assert settings.model == "gpt-5.4-nano"
    assert settings.model_reasoning_effort == "low"
    assert settings.safety_model == "guard"
    assert settings.model_timeout_seconds == 30.0


@pytest.mark.parametrize("timeout", ["", "soon", "0", "-5", "nan", "inf"])
def test_invalid_model_timeout_fails_at_startup(timeout: str) -> None:
    with pytest.raises(ValueError, match="MODEL_TIMEOUT_SECONDS"):
        load_settings({"MODEL_TIMEOUT_SECONDS": timeout})


def test_invalid_dapr_port_fails_at_startup() -> None:
    with pytest.raises(ValueError, match="DAPR_HTTP_PORT"):
        load_settings({"DAPR_HTTP_PORT": "abc"})


def test_the_profile_step_defaults_match_the_local_stack() -> None:
    settings = load_settings({})
    assert (settings.files, settings.secrets) == ("files", "secrets")
    assert settings.embedding_model == "nomic-embed-text"
    assert settings.documentdb_database == "careercrew"
    assert settings.documentdb_uri_secret == "documentdb-uri"  # noqa: S105 (a name)


def test_the_profile_step_values_come_from_the_environment() -> None:
    settings = load_settings(
        {
            "DAPR_FILES": "blobs",
            "DAPR_SECRETS": "vault",
            "MODEL_EMBEDDING": "text-embedding-3-small",
            "DOCUMENTDB_DATABASE": "cc",
            "DOCUMENTDB_URI_SECRET": "db-address",
        }
    )
    assert (settings.files, settings.secrets) == ("blobs", "vault")
    assert settings.embedding_model == "text-embedding-3-small"
    assert (settings.documentdb_database, settings.documentdb_uri_secret) == ("cc", "db-address")
