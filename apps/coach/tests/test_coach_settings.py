import pytest

from careercrew_coach.settings import load_settings


def test_defaults_match_the_local_stack() -> None:
    settings = load_settings({})

    assert settings.public_url == "http://127.0.0.1:8003"
    assert (settings.model_provider, settings.model_base_url, settings.model) == (
        "ollama",
        "http://localhost:11434/v1",
        "qwen3:4b",
    )
    assert settings.model_reasoning_effort is None
    assert settings.model_timeout_seconds == 300.0


def test_every_setting_comes_from_the_environment() -> None:
    settings = load_settings(
        {
            "COACH_PUBLIC_URL": "https://coach.example.com/",
            "MODEL_PROVIDER": "foundry",
            "MODEL_BASE_URL": "https://models.test/v1",
            "MODEL_COACH": "some-model",
            "MODEL_REASONING_EFFORT": " none ",
            "MODEL_TIMEOUT_SECONDS": "30",
        }
    )

    assert settings.public_url == "https://coach.example.com"
    assert (settings.model_provider, settings.model_base_url, settings.model) == (
        "foundry",
        "https://models.test/v1",
        "some-model",
    )
    assert (settings.model_reasoning_effort, settings.model_timeout_seconds) == ("none", 30.0)


@pytest.mark.parametrize("value", ["0", "-1", "soon", "nan", "inf"])
def test_a_timeout_that_is_not_a_positive_number_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="MODEL_TIMEOUT_SECONDS"):
        load_settings({"MODEL_TIMEOUT_SECONDS": value})
