import pytest

from careercrew_api.settings import load_settings


def test_defaults_match_local_dapr() -> None:
    settings = load_settings({})
    assert settings.dapr_base_url == "http://127.0.0.1:3500"
    assert settings.pubsub == "jobs"
    assert settings.jobs_topic == "runs"
    assert settings.statestore == "statestore"


def test_values_come_from_the_environment() -> None:
    settings = load_settings(
        {
            "DAPR_HTTP_PORT": "3600",
            "DAPR_PUBSUB": "queue",
            "JOBS_TOPIC": "t",
            "DAPR_STATESTORE": "state",
        }
    )
    assert settings.dapr_base_url == "http://127.0.0.1:3600"
    assert settings.pubsub == "queue"
    assert settings.jobs_topic == "t"
    assert settings.statestore == "state"


@pytest.mark.parametrize("port", ["", "abc", "0", "70000"])
def test_invalid_dapr_port_fails_at_startup(port: str) -> None:
    with pytest.raises(ValueError, match="DAPR_HTTP_PORT"):
        load_settings({"DAPR_HTTP_PORT": port})
