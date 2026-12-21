"""Render attributed conversations as passive, interlinked Markdown."""

from __future__ import annotations

import re
from collections import defaultdict

from aclarai_contracts import ChatDigest, ChatExcerpt, Page

from . import Conflict, digest

MARKER = "<!-- aclarai-generated -->\n\n"
# Do not let untrusted turns introduce Markdown links, HTML, images, block
# references, Obsidian embeds, inline expressions, or their own headings.
_SPECIAL = re.compile(r"[\\&<>\[\](){}!`*_#$~|^%:@=+\x00-\x1f\x7f]")


def _text(value: str) -> str:
    return _SPECIAL.sub(lambda m: f"&#{ord(m[0])};", " ".join(value.split()))


def _title(chat):
    return _text(chat.document.passages[0].title)


def _file(chat, kind="Digest"):
    return f"{kind}-{digest(chat.document.ref.source_id)[:16]}.md"


def _topic(term):
    slug = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")[:48]
    return f"Topic-{slug or 'term'}-{digest(term)[:12]}.md"


def _quote(chat: ChatDigest, excerpt: ChatExcerpt) -> str:
    doc = chat.document
    turn = doc.passages[excerpt.turn - 1]
    quote = _text(excerpt.resolve(doc))
    before = turn.text[: excerpt.start].rstrip()
    if before and not before.endswith((".", "!", "?", "。", "！", "？")):
        quote = "…" + quote
    if turn.text[excerpt.end :].strip() and not excerpt.resolve(doc).rstrip().endswith(
        (".", "!", "?", "。", "！", "？")
    ):
        quote += "…"
    anchor = f"turn-{excerpt.turn}"
    return (
        f"**{_text(turn.role)}** · [Turn {excerpt.turn}]({_file(chat, 'Chat')}#{anchor})\n\n"
        f"> {quote}"
    )


def render_chats(
    chats: tuple[ChatDigest, ...], *, library: tuple[Page, ...] = ()
) -> dict[str, bytes]:
    """Render the collection and validate optional synthesis links before publication."""
    if not chats or any(
        c.document.ref.scope != chats[0].document.ref.scope
        or c.document.ref.scope.provider != "chats"
        for c in chats
    ):
        raise Conflict("expected a single local chat collection")
    pages = {}
    topics = defaultdict(list)
    index = ["# Conversation index", "## Conversations"]

    def add(name, sections):
        if name in pages:
            raise Conflict("duplicate generated page")
        pages[name] = (MARKER + "\n\n".join(sections) + "\n").encode()

    for chat in sorted(
        chats, key=lambda c: (_title(c).casefold(), c.document.ref.source_id)
    ):
        doc = chat.document
        title = _title(chat)
        transcript, summary = _file(chat, "Chat"), _file(chat)
        count = len(doc.passages)
        index.append(
            f"- [{title}]({summary}) · [Transcript]({transcript}) · {count} "
            + ("turn" if count == 1 else "turns")
        )
        detail = [f"# {title}", f"[Index](Index.md) · [Digest]({summary})"]
        for number, part in enumerate(doc.passages, 1):
            # Prefix every physical line, including empty ones, to preserve
            # multiline turns without introducing free-standing markup.
            body = "  \n".join("> " + _text(line) for line in part.text.splitlines())
            detail.extend([f"## turn-{number}", f"**{_text(part.role)}**", body])
        detail.extend(
            [
                "## Source",
                f"Conversation `{digest(doc.ref.source_id)[:16]}`  \nRevision `{_text(doc.ref.revision)}`",
            ]
        )
        add(transcript, detail)
        sections = [
            f"# {title}",
            f"[Index](Index.md) · [Full transcript]({transcript})",
            "## Selected passages",
            "These are excerpts from the conversation. Check the full exchange before relying on a reply.",
            *(_quote(chat, span) for span in chat.highlights),
        ]
        if chat.connections:
            links = []
            for span in chat.connections:
                topics[span.topic].append((chat, span))
                links.append(f"[{_text(span.topic)}]({_topic(span.topic)})")
            sections.extend(["## Also discussed in other chats", " · ".join(links)])
        add(summary, sections)

    if topics:
        index.append("## Shared topics")
        for term, group in sorted(topics.items()):
            if len({c.document.ref.source_id for c, _ in group}) < 2:
                raise Conflict("topic requires distinct sources")
            index.append(
                f"- [{_text(term)}]({_topic(term)}) · {len(group)} conversations"
            )
            sections = [
                f"# {_text(term)}",
                "[Index](Index.md)",
                "These conversations use the same wording. They may describe different situations.",
            ]
            for chat, span in group:
                sections.extend(
                    [f"## [{_title(chat)}]({_file(chat)})", _quote(chat, span)]
                )
                # Two questions can share a topic and say little by themselves.
                # Include nearby replies with their own attribution, without
                # representing them as assertions supported by the other chat.
                following = [
                    _quote(chat, later)
                    for later in chat.highlights
                    if span.turn < later.turn <= span.turn + 2
                ]
                if following:
                    sections.extend(["*Later in this conversation*", *following])
            add(_topic(term), sections)
    if library:
        from .tiers import render_tiers

        guides: list[str] = []
        render_tiers(chats, library, pages, guides)
        index[1:1] = guides
    add("Index.md", index)
    return pages
