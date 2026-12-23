"""No live vault. Prove ownership and retry behavior with disposable directories."""

import os
import re
from pathlib import Path

import pytest
from aclarai_contracts import ChatDigest, ChatExcerpt, Document, Passage, Ref, Scope

from aclarai_obsidian import (
    Conflict,
    chat_publication,
    paragraphs,
    publish_chats,
    render_chats,
)


def chat(key="a", text="A rain garden?", link=False):
    doc = Document(
        Ref(Scope("chats", "local"), key, "doc", "r1"),
        "conversation",
        (Passage(key, "r1", text, 0, len(text), "Notes on " + key, "user"),),
    )
    return ChatDigest(
        doc,
        (ChatExcerpt(1, 0, len(text)),),
        (ChatExcerpt(1, 0, len(text), "rain garden"),) if link else (),
    )


@pytest.fixture
def setup(tmp_path):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    return tmp_path / "vault", state


def contents(root):
    return {p.name: p.read_bytes() for p in (root / "aclarai").iterdir()}


def test_links_markers_and_passive_transcripts():
    chats = (
        chat(link=True),
        chat(
            "b",
            "Test the rain garden.\n![[other]] <script> https://example.org/ **x**\n"
            + chr(96) * 3
            + "dataview",
            True,
        ),
    )
    pages = render_chats(chats)
    assert len(pages) == 6
    assert pages == render_chats(tuple(reversed(chats)))
    for path, data in pages.items():
        assert (
            data.startswith(b"<!-- aclarai-generated -->")
            and b"hindsight-generated" not in data
        )
        assert not tuple(paragraphs(Path(path), data.decode()))
        for name, anchor in re.findall(r"\]\(([^)#]+)(?:#([^)]+))?\)", data.decode()):
            assert name in pages
            if anchor:
                assert "## " + anchor in pages[name].decode().lower()
        for raw in (b"![[", b"<script>", b"https:", b"**x**", bytes([96] * 3)):
            assert raw not in data
    with pytest.raises(Conflict):
        render_chats((chats[0],))
    with pytest.raises(Conflict):
        render_chats((chat(), chat()))


def test_repeated_publish_and_refresh_preserve_human_work(setup):
    vault, state = setup
    initial = (chat(),)
    assert publish_chats(vault, initial, state, dry_run=True)["action"] == "create"
    assert not vault.exists() and not list(state.iterdir())
    assert publish_chats(vault, initial, state)["changed"]
    original = contents(vault)
    assert original == render_chats(initial)
    marker = vault / ".obsidian"
    marker.mkdir()
    note = vault / "Handwritten.md"
    note.write_text("Private")
    assert publish_chats(vault, initial, state)["action"] == "unchanged"
    updated = (chat(text="A revised question."),)
    assert publish_chats(vault, updated, state, dry_run=True)["action"] == "refresh"
    assert contents(vault) == original
    assert publish_chats(vault, updated, state)["action"] == "refresh"
    assert contents(vault) == render_chats(updated)
    assert set(contents(vault)) == set(original)
    (backup,) = state.glob("chat-set-*")
    assert {f.name: f.read_bytes() for f in backup.iterdir()} == original
    assert note.read_text() == "Private" and not list(marker.iterdir())


@pytest.mark.parametrize(
    "conflict",
    [
        "unknown",
        "extra",
        "file",
        "missing",
        "manual",
        "hardlink",
        "symlink",
        "folder",
        "renamed",
        "receipt",
        "alias",
        "lost",
        "linked-parent",
    ],
)
def test_hold_unowned_or_changed_targets(setup, conflict):
    vault, state = setup
    original = (chat(),)
    publish_chats(vault, original, state)
    owned = vault / "aclarai"
    index = owned / "Index.md"
    (receipt,) = state.glob("chat-vault-*.json")
    if conflict == "unknown":
        receipt.unlink()
    if conflict == "extra":
        (owned / ".untracked").write_text("keep")
    if conflict == "file":
        index.unlink()
        index.write_bytes(render_chats(original)["Index.md"])
        index.chmod(0o600)
    if conflict == "missing":
        index.unlink()
    if conflict == "manual":
        index.write_text("handwritten")
    if conflict == "hardlink":
        os.link(index, vault / "outside")
    if conflict == "symlink":
        index.rename(vault / "note")
        index.symlink_to(vault / "note")
    if conflict == "folder":
        owned.rename(vault / "outside")
        owned.symlink_to(vault / "outside")
    if conflict == "renamed":
        vault.rename(state.parent / "elsewhere")
        vault.mkdir()
    if conflict == "receipt":
        receipt.write_text("{}")
    if conflict == "alias":
        alias = state.parent / "alias"
        alias.symlink_to(vault)
        vault = alias
    if conflict == "lost":
        vault.rename(state.parent / "backup")
    if conflict == "linked-parent":
        alias = state.parent / "alias"
        alias.symlink_to(state.parent)
        vault = alias / "vault"
    with pytest.raises(Conflict):
        publish_chats(vault, (chat("b"),), state)
    if conflict == "manual":
        assert index.read_text() == "handwritten"
    if conflict == "lost":
        assert not vault.exists()


@pytest.mark.parametrize("initial", [True, False])
@pytest.mark.parametrize("after", [True, False])
def test_interrupted_exchange_is_recoverable(setup, monkeypatch, initial, after):
    vault, state = setup
    if not initial:
        publish_chats(vault, (chat(),), state)
    new = (chat("b"),)
    move = chat_publication._move

    def interrupt(*args, **kwargs):
        if after:
            move(*args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as interrupted:
        interrupted.setattr(chat_publication, "_move", interrupt)
        with pytest.raises(KeyboardInterrupt):
            publish_chats(vault, new, state)
    assert publish_chats(vault, new, state)["changed"] != after
    assert contents(vault) == render_chats(new)
    assert publish_chats(vault, (chat(),), state)["changed"]


def test_a_last_moment_save_is_put_back(setup, monkeypatch):
    vault, state = setup
    publish_chats(vault, (chat(),), state)
    move = chat_publication._move
    index = vault / "aclarai" / "Index.md"

    def race(*args, **kwargs):
        monkeypatch.setattr(chat_publication, "_move", move)
        index.write_text("new independent edit")
        move(*args, **kwargs)

    monkeypatch.setattr(chat_publication, "_move", race)
    with pytest.raises(Conflict):
        publish_chats(vault, (chat("b"),), state)
    assert index.read_text() == "new independent edit"


def test_tracked_chat_refresh_checks_receipt(setup, monkeypatch):
    from aclarai_obsidian import delivery

    vault, state = setup
    original = (chat(),)
    publish_chats(vault, original, state)
    index = vault / "aclarai" / "Index.md"
    index.chmod(0o400)
    index.chmod(0o600)
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    assert publish_chats(vault, original, state)["action"] == "unchanged"
    assert publish_chats(vault, (chat("b"),), state)["action"] == "refresh"
    index.write_bytes(b"My notes")
    with pytest.raises(Conflict):
        publish_chats(vault, original, state)
    assert index.read_bytes() == b"My notes"


def test_chat_rechecks_staging_without_a_callback(setup, monkeypatch):
    from aclarai_obsidian import delivery

    vault, state = setup
    prepare = chat_publication._prepare

    def earlier_status(*args, **kwargs):
        manifest = prepare(*args, **kwargs)
        # Model a file marked after preparation, before it reaches the vault.
        manifest["nodes"]["Index.md"][-1] -= 1
        return manifest

    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    monkeypatch.setattr(chat_publication, "_prepare", earlier_status)
    with pytest.raises(Conflict):
        publish_chats(vault, (chat(),), state)
    assert not (vault / "aclarai").exists()
