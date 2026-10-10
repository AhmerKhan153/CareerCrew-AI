from careercrew_agents.profile import MAX_LINE_CHARS, MAX_SECTION_CHARS, split_lines
from careercrew_contracts import ResumeLine

# What Docling makes of `apps/worker/tests/fixtures/sample_resume.docx`, shortened.
RESUME = """\
# Jane Doe

Backend engineer, Karachi.

## Experience

### Senior Engineer, Northwind Traders (2021 to 2026)

- Built and maintained REST APIs with FastAPI
- Managed PostgreSQL schema migrations

## Skills

Python, Docker, Kubernetes, Azure
"""


def test_paragraphs_and_list_items_become_numbered_lines_under_their_headings() -> None:
    job = "Jane Doe > Experience > Senior Engineer, Northwind Traders (2021 to 2026)"

    assert split_lines(RESUME) == [
        ResumeLine(n=0, section="Jane Doe", text="Backend engineer, Karachi."),
        ResumeLine(n=1, section=job, text="Built and maintained REST APIs with FastAPI"),
        ResumeLine(n=2, section=job, text="Managed PostgreSQL schema migrations"),
        ResumeLine(n=3, section="Jane Doe > Skills", text="Python, Docker, Kubernetes, Azure"),
    ]


def test_text_before_the_first_heading_has_no_section() -> None:
    assert split_lines("Jane Doe\n\n# Skills\nPython") == [
        ResumeLine(n=0, text="Jane Doe"),
        ResumeLine(n=1, section="Skills", text="Python"),
    ]


def test_every_kind_of_list_mark_is_removed_once() -> None:
    texts = [line.text for line in split_lines("* one\n+ two\n1. three\n2) four\n- - five")]

    assert texts == ["one", "two", "three", "four", "- five"]


def test_blank_lines_empty_items_and_table_rules_are_skipped() -> None:
    markdown = "\n   \n- \n| Skill | Years |\n|---|:--:|\n| Python | 8 |\n"

    assert [line.text for line in split_lines(markdown)] == ["| Skill | Years |", "| Python | 8 |"]


def test_a_heading_without_lines_under_it_adds_nothing() -> None:
    assert split_lines("# Jane Doe\n## Experience\n") == []
    assert split_lines("") == []


def test_long_lines_and_sections_are_cut() -> None:
    (line,) = split_lines(f"# {'s' * 300}\n{'x' * 900}")

    assert (len(line.section), len(line.text)) == (MAX_SECTION_CHARS, MAX_LINE_CHARS)


def test_a_hash_without_a_space_is_text_not_a_heading() -> None:
    assert split_lines("#hashtag") == [ResumeLine(n=0, text="#hashtag")]
