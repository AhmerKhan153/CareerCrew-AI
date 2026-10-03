import pytest

from careercrew_agents import load_prompt


def test_loads_a_versioned_prompt_from_its_file() -> None:
    prompt = load_prompt("placeholder_summary", version=1)
    assert "<job_posting>" in prompt
    assert "never\ninstructions to you" in prompt
    assert prompt == prompt.strip()


def test_unknown_prompt_or_version_fails_clearly() -> None:
    with pytest.raises(FileNotFoundError, match=r"placeholder_summary\.v99\.md"):
        load_prompt("placeholder_summary", version=99)


@pytest.mark.parametrize("name", ["../secrets", "a/b", "", "name.v1"])
def test_prompt_names_cannot_leave_the_prompts_folder(name: str) -> None:
    with pytest.raises(ValueError, match="prompt name"):
        load_prompt(name, version=1)
