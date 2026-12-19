"""Watch events and sync records preserve their distinct historical formats."""

import hashlib

import pytest

from aclarai_obsidian.legacy_blocks import (
    BlockParser,
    concept_name,
    concept_semantic_text,
    find_summary,
)


def test_sync_dicts_and_watcher_events(tmp_path):
    parser = BlockParser()
    inline = "  Café   example. <!-- aclarai:id=item ver=3 -->"
    body = "Title\n" + inline + "\n^item\nMore text. <!-- aclarai:id=other -->"
    content = body + "\n<!-- aclarai:id=file ver=2 -->\n"
    checksum = hashlib.sha256("Café example.".encode()).hexdigest()
    records = parser.extract_aclarai_blocks(content)
    assert [record["aclarai_id"] for record in records] == ["item", "other", "file"]
    assert records[0] == {
        "aclarai_id": "item",
        "version": 3,
        "semantic_text": "Café   example.",
        "content_hash": checksum,
        "comment_position": content.index("<!--"),
    }
    assert records[1]["version"] == 1
    assert parser.find_block_by_id(content, "file")["semantic_text"] == body
    assert parser.find_block_by_id(content, "missing") is None
    page = tmp_path / "blocks.md"
    with pytest.raises(FileNotFoundError):
        parser.parse_file(page)
    page.write_text(content, encoding="utf-8")
    file, item = parser.parse_file(page)
    assert (file.block_type, file.content) == ("file", body)
    assert (item.block_type, item.content_hash) == ("inline", checksum)
    assert content[item.start_pos : item.end_pos] == inline.strip()


def test_watch_differences_distinguish_version_change_from_whitespace():
    parser = BlockParser()
    original = "One. <!-- aclarai:id=a ver=1 -->\nTwo. <!-- aclarai:ID=c-d VER=2 -->"
    previous = parser.parse_content(original)
    unchanged = parser.parse_content(original.replace("One.", "  One. "))
    assert parser.compare_blocks(previous, unchanged) == {
        "added": [],
        "deleted": [],
        "modified": [],
    }
    updated = parser.parse_content(
        original.replace("id=a", "id=b").replace("VER=2", "VER=3")
    )
    changes = parser.compare_blocks(previous, updated)
    assert [e["aclarai_id"] for e in changes["added"]] == ["b"]
    assert [e["aclarai_id"] for e in changes["deleted"]] == ["a"]
    assert changes["modified"] == [
        {
            "aclarai_id": "c-d",
            "block_type": "inline",
            "old_version": 2,
            "new_version": 3,
            "old_hash": previous[1].content_hash,
            "new_hash": previous[1].content_hash,
        }
    ]


def test_concept_text_retains_internal_whitespace():
    content = (
        "  # Title\n\nA  phrase.\n<!-- aclarai:id=concept_x ver=1 -->\n ^concept_x"
    )
    assert concept_name(content) == "x"
    assert concept_name("# No metadata") is None
    assert concept_semantic_text(content) == "# Title\n\nA  phrase."


def test_summary_lookup_matches_the_whole_id_and_skips_symlinks(tmp_path):
    directory = tmp_path / "generated"
    directory.mkdir()
    other = tmp_path / "human.md"
    other.write_text("<!-- aclarai:id=ref ver=3 -->", encoding="utf-8")
    (directory / "alias.md").symlink_to(other)
    (directory / "bad.md").write_bytes(b"\xff")
    (directory / "prefix.md").write_text(
        "<!-- aclarai:id=ref2 ver=1 -->", encoding="utf-8"
    )
    assert find_summary(directory, "ref") is None
    page = directory / "sub" / "match.md"
    page.parent.mkdir()
    page.write_text("<!-- aclarai:id=ref ver=1 -->", encoding="utf-8")
    assert find_summary(directory, "ref") == page


def test_utterances_keep_the_speaker_and_multiline_text_without_a_final_anchor():
    from aclarai_obsidian.legacy_blocks import parse_tier1_utterances

    text = """<!-- aclarai:title=Conversation -->
<!-- aclarai:created_at=2020-01-01 -->
Dr. A: The system
sent a pulse.
<!-- aclarai:id=blk_first ver=1 -->
^blk_first
B: Next turn.
<!-- aclarai:id=blk_b ver=2 -->"""
    assert parse_tier1_utterances(text) == [
        {
            "aclarai_id": "blk_first",
            "speaker": "Dr. A",
            "text": "The system sent a pulse.",
        },
        {"aclarai_id": "blk_b", "speaker": "B", "text": "Next turn."},
    ]
    assert parse_tier1_utterances("A: No marker") == []
