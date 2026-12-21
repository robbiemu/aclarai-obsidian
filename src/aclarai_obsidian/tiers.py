"""Render passive Markdown from attributed chat summaries and their internal links."""

from __future__ import annotations

import re
from collections import defaultdict

from aclarai_contracts import ChatDigest, Page, Ref

from . import Conflict
from .chats import MARKER, _file, _text, _title

_NAMES = {"synthesis": "Summary", "concept": "Concept", "subject": "Subject"}
_SECTIONS = {"synthesis": "Summaries", "concept": "Concepts", "subject": "Subjects"}
_LINK = re.compile(
    r"\[\[(?:cite:([1-9][0-9]{0,8})|generated:([a-z]+-[a-f0-9]{24})\|([^\[\]\n|]+))\]\]"
)


def _source(ref: Ref, documents: dict[str, ChatDigest]) -> tuple[ChatDigest, int]:
    chat = documents.get(ref.source_id)
    match = re.fullmatch(r"turn-([1-9][0-9]{0,8})", ref.unit_id)
    if (
        not chat
        or not match
        or chat.document.ref.scope != ref.scope
        or chat.document.ref.revision != ref.revision
        or int(match[1]) > len(chat.document.passages)
    ):
        raise Conflict("missing or revised source turn")
    number = int(match[1])
    turn = chat.document.passages[number - 1]
    if not (
        type(ref.start) is int
        and type(ref.end) is int
        and turn.start <= ref.start < ref.end <= turn.end
    ):
        raise Conflict("citation outside its turn")
    return chat, number


def _name(page: Page) -> str:
    category = _NAMES.get(page.kind)
    if (
        not category
        or not re.fullmatch(category.lower() + r"-[a-f0-9]{24}", page.id)
        or not page.citations
        or not page.title.strip()
        or page.origin != "derived"
        or not page.body.strip()
        or len(set(page.citations)) != len(page.citations)
    ):
        raise Conflict("invalid higher-tier page")
    return category + page.id[len(category) :] + ".md"


def _inline(line, names, citations, used):
    # The full Sources section below already links every passage. A long
    # run of bare numeric links obscures the summary in large collections.
    if line.startswith("[[cite:") and len(line) > 85:
        markers = list(_LINK.finditer(line))
        if (
            len(markers) > 8
            and all(m[1] for m in markers)
            and " ".join(m[0] for m in markers) == line
        ):
            numbers = [int(m[1]) for m in markers]
            first, last = numbers[0], numbers[-1]
            if last <= len(citations) and numbers == list(range(first, last + 1)):
                used.update(numbers)
                return f"See entries {first}–{last} in the source list below for {len(numbers)} more passages."
    result = []
    cursor = 0
    for token in _LINK.finditer(line):
        plain = line[cursor : token.start()]
        if "[[" in plain or "]]" in plain:
            raise Conflict("malformed knowledge link")
        if plain:
            result.append(_text(plain))
        if token[1]:
            i = int(token[1])
            if i > len(citations):
                raise Conflict("missing source link")
            used.add(i)
            chat, turn = citations[i - 1]
            result.append(f"[{i}]({_file(chat, 'Chat')}#turn-{turn})")
        else:
            dest = names.get(token[2])
            if dest is None:
                raise Conflict("missing concept or subject")
            result.append(f"[{_text(token[3])}]({dest})")
        cursor = token.end()
    if "[[" in line[cursor:] or "]]" in line[cursor:]:
        raise Conflict("unresolved knowledge link")
    result.append(_text(line[cursor:]))
    return " ".join(p for p in result if p)


def render_tiers(
    chats: tuple[ChatDigest, ...],
    library: tuple[Page, ...],
    pages: dict[str, bytes],
    index: list[str],
) -> None:
    """Resolve every citation and target against this exact publication."""
    documents = {c.document.ref.source_id: c for c in chats}
    names = {page.id: _name(page) for page in library}
    if len(names) != len(library) or len(set(names.values())) != len(names):
        raise Conflict("duplicate higher-tier identifier")
    sections = defaultdict(list)
    related = defaultdict(list)
    for page in sorted(library, key=lambda p: (p.title.casefold(), p.id)):
        citations = [_source(ref, documents) for ref in page.citations]
        filename = names[page.id]
        title = _text(page.title)
        sections[page.kind].append(f"- [{title}]({filename})")
        lines = [f"# {_NAMES[page.kind]} · {title}", "", "[Index](Index.md)", ""]
        used = set()
        for line in page.body.splitlines():
            prefix = (
                "## "
                if line.startswith("## ")
                else "- "
                if line.startswith("- ")
                else ""
            )
            lines.append(prefix + _inline(line[len(prefix) :], names, citations, used))
        if len(used) != len(citations):
            raise Conflict("unreferenced source in higher-tier page")
        lines.extend(["", "## Sources", ""])
        for n, (chat, turn) in enumerate(citations, 1):
            passage = chat.document.passages[turn - 1]
            ref = page.citations[n - 1]
            start, end = ref.start - passage.start, ref.end - passage.start
            lines.append(
                f"{n}. [{_title(chat)} · {_text(passage.role)} · turn {turn}]({_file(chat, 'Chat')}#turn-{turn})"
                f" · characters {start + 1}–{end}"
            )
        if page.kind == "synthesis":
            for doc in dict.fromkeys(r.source_id for r in page.citations):
                related[_file(documents[doc])].append(f"- [{title}]({filename})")
        pages[filename] = (MARKER + "\n".join(lines) + "\n").encode()
    for kind in ("subject", "synthesis", "concept"):
        if kind in sections:
            index.extend(["## " + _SECTIONS[kind], "\n".join(sections[kind])])
    for filename, links in related.items():
        pages[filename] += ("\n## Summaries\n\n" + "\n".join(links) + "\n").encode()
