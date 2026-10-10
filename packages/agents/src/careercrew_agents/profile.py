"""Splits a resume's Markdown into lines. Plain code: no model reads the resume here.

A line is one paragraph, list item or table row. Headings are not lines: they become the
`section` of the lines under them, joined from the outermost in (`Experience > Engineer, Acme`),
so a line still says where it stood once it is stored on its own.
"""

import re

from careercrew_contracts import ResumeLine

# A resume line is a sentence or two; longer text is cut so one line cannot flood a prompt.
MAX_LINE_CHARS = 500
MAX_SECTION_CHARS = 200

_HEADING = re.compile(r"(#{1,6})\s+(.*)")
_LIST_MARK = re.compile(r"(?:[-*+]|\d{1,3}[.)])\s+")
_TABLE_RULE = re.compile(r"[|:\-\s]+")


def split_lines(markdown: str) -> list[ResumeLine]:
    """The resume's lines in reading order, numbered from 0. Empty when there is no text."""
    lines: list[ResumeLine] = []
    headings: dict[int, str] = {}
    for raw in markdown.splitlines():
        text = raw.strip()
        if not text or _TABLE_RULE.fullmatch(text):
            continue
        heading = _HEADING.fullmatch(text)
        if heading:
            level = len(heading.group(1))
            # A new heading ends every heading at its own level or deeper.
            headings = {at: title for at, title in headings.items() if at < level}
            headings[level] = heading.group(2).strip()
            continue
        text = _LIST_MARK.sub("", text, count=1).strip()
        if text:
            section = " > ".join(headings[at] for at in sorted(headings))
            lines.append(
                ResumeLine(
                    n=len(lines),
                    section=section[:MAX_SECTION_CHARS],
                    text=text[:MAX_LINE_CHARS],
                )
            )
    return lines
