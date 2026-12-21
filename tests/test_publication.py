from dataclasses import replace

import pytest
from aclarai_contracts import Page, Ref, Scope

from aclarai_obsidian import Conflict, Publisher, digest, paragraphs


@pytest.mark.parametrize(
    "provider,marker",
    [("hindsight", "hindsight-generated"), ("neo4j", "aclarai-generated")],
)
def test_managed_reference(tmp_path, provider, marker):
    vault = tmp_path / "scratch"
    vault.mkdir()
    scope = Scope(provider, "study")
    record = Page(
        "a",
        "Trial",
        "Results remain open.",
        "topic",
        (Ref(scope, "d", "a", "1"),),
        ("original",),
        "stock",
    )
    publisher = Publisher(vault, tmp_path / "state", scope)
    stem, changed, sha = publisher.publish(record)
    assert changed
    path = publisher.generated / (stem + ".md")
    content = path.read_text()
    assert digest(content) == sha and digest(record.body) in content
    assert "original" in content and marker in content
    assert content.count("-generated") == 1
    assert publisher.publish(replace(record, title="Renamed")) == (stem, False, sha)
    for body in ("", "pending", "TODO"):
        with pytest.raises(Conflict):
            publisher.publish(replace(record, body=body))
        assert path.read_text() == content
    path.write_text("Human edit")
    with pytest.raises(Conflict):
        publisher.publish(record)
    assert path.read_text() == "Human edit"


def test_prose_boundaries():
    text = "---\nkey: val\n---\n# Heading\n\nFirst.\r\n\r\n~~~\ncode\n~~~\n\nLast.\n"
    parts = list(paragraphs("note.md", text))
    assert [p.text for p in parts] == ["First.", "Last."]
    assert all(text[p.start : p.end] == p.text for p in parts)
