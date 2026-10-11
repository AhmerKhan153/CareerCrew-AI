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
    assert settings.tailor_model == "qwen3:4b"
    assert settings.critic_model == "phi4-mini"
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
            "MODEL_TAILOR": "gpt-5.4-mini",
            "MODEL_CRITIC": "other-family-small",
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
    assert settings.tailor_model == "gpt-5.4-mini"
    assert settings.critic_model == "other-family-small"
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


def test_the_match_step_defaults_match_the_local_stack() -> None:
    settings = load_settings({})
    assert settings.mcp_url == "http://127.0.0.1:8002/mcp"
    assert settings.mcp_timeout_seconds == 60.0
    assert 0 < settings.match_min_score < 1


def test_the_match_step_values_come_from_the_environment() -> None:
    settings = load_settings(
        {"MCP_URL": "https://tools.test/mcp", "MCP_TIMEOUT_SECONDS": "5", "MATCH_MIN_SCORE": "0.8"}
    )
    assert settings.mcp_url == "https://tools.test/mcp"
    assert (settings.mcp_timeout_seconds, settings.match_min_score) == (5.0, 0.8)


@pytest.mark.parametrize("timeout", ["", "soon", "0", "-5", "nan", "inf"])
def test_invalid_mcp_timeout_fails_at_startup(timeout: str) -> None:
    with pytest.raises(ValueError, match="MCP_TIMEOUT_SECONDS"):
        load_settings({"MCP_TIMEOUT_SECONDS": timeout})


@pytest.mark.parametrize("score", ["", "high", "-0.1", "1.5", "nan", "inf"])
def test_a_lowest_match_score_outside_zero_to_one_fails_at_startup(score: str) -> None:
    with pytest.raises(ValueError, match="MATCH_MIN_SCORE"):
        load_settings({"MATCH_MIN_SCORE": score})


@pytest.mark.parametrize("critic", ["qwen3:4b", " QWEN3:4B "])
def test_the_critic_may_not_be_the_tailors_own_model(critic: str) -> None:
    with pytest.raises(ValueError, match="MODEL_CRITIC must not be the same model"):
        load_settings({"MODEL_TAILOR": "qwen3:4b", "MODEL_CRITIC": critic})


def test_the_coach_step_settings_default_to_the_local_stack_and_come_from_the_environment() -> None:
    assert load_settings({}).coach_url == "http://127.0.0.1:8003"
    assert load_settings({}).coach_timeout_seconds == 300.0

    settings = load_settings({"COACH_URL": "https://coach.test/", "COACH_TIMEOUT_SECONDS": "20"})

    assert (settings.coach_url, settings.coach_timeout_seconds) == ("https://coach.test", 20.0)
    with pytest.raises(ValueError, match="COACH_TIMEOUT_SECONDS"):
        load_settings({"COACH_TIMEOUT_SECONDS": "soon"})
