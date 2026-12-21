"""Only the host can supply link targets, even for a model-assisted summary."""

from dataclasses import replace

import pytest
from aclarai_contracts import Page, Ref
from test_chat_publication import chat

from aclarai_obsidian import Conflict, publish_chats, render_chats


def page():
    source = chat().document
    ref = Ref(
        source.ref.scope, source.ref.source_id, "turn-1", source.ref.revision, 0, 6
    )
    return Page(
        "summary-" + "a" * 24,
        "Example",
        "A reported result. [[cite:1]]",
        "synthesis",
        (ref,),
    )


def test_passive_links_to_turns_and_generated_pages(tmp_path):
    p = page()
    c = replace(
        p,
        kind="concept",
        id="concept-" + "b" * 24,
        body="## Examples\n\n- ![x](file:///x) <x> [[cite:1]]",
    )
    p = replace(
        p, title="Hello <x>", body=p.body + f"\n\n[[generated:{c.id}|See this]]"
    )
    pages = render_chats((chat(),), library=(p, c))
    text = "\n".join(d.decode() for d in pages.values())
    assert "#turn-1" in text and "[See this](Concept-" in text
    assert "![x]" not in text and "<x>" not in text
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    root = tmp_path / "target"
    publish_chats(root, (chat(),), state, library=(p, c))
    assert pages == {p.name: p.read_bytes() for p in (root / "aclarai").glob("*.md")}


@pytest.mark.parametrize(
    "value",
    [
        {"revision": "not-current"},
        {"source_id": "another-doc"},
        {"start": 10, "end": 32},
        {"unit_id": "turn-2"},
        {"unit_id": "turn-0"},
    ],
)
def test_exact_citation_or_no_render(value):
    p = page()
    with pytest.raises(Conflict):
        render_chats(
            (chat(),),
            library=(replace(p, citations=(replace(p.citations[0], **value),)),),
        )


@pytest.mark.parametrize(
    "body",
    [
        "No references",
        "[[cite:2]]",
        "[[cite:0]]",
        "[[cite:1]] [[other]]",
        "[[cite:1]] [[generated:concept-" + "c" * 24 + "|missing]]",
    ],
)
def test_require_resolved_links_and_complete_support(body):
    with pytest.raises(Conflict):
        render_chats((chat(),), library=(replace(page(), body=body),))


def test_long_source_lists_link_every_turn_without_a_wall_of_numbers():
    p = page()
    chats = tuple(chat(str(n)) for n in range(12))
    citations = tuple(replace(p.citations[0], source_id=str(n)) for n in range(12))
    body = (
        p.body
        + "\n\n## Further reports\n\n"
        + " ".join(f"[[cite:{n}]]" for n in range(2, 13))
    )
    summary = replace(p, citations=citations, body=body)
    pages = render_chats(chats, library=(summary,))
    result = next(
        text.decode() for key, text in pages.items() if key.startswith("Summary-")
    )
    assert "entries 2–12" in result and result.count("#turn-1)") == 13
    with pytest.raises(Conflict):
        render_chats(chats, library=(replace(summary, body=body + " [[cite:13]]"),))
