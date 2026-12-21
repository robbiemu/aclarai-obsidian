"""Only fabricated scratch, state and Obsidian directories are used here."""

import json
import os
from pathlib import Path

import pytest
from aclarai_contracts import Page, Ref, Scope

from aclarai_obsidian import Conflict, Publisher, canonical, delivery

RELATIVE = "aclarai/Generated"


def render(root, name, kind, origin, workspace="study"):
    scope = Scope("hindsight", workspace)
    page = Page(
        name,
        "Synthetic",
        "An invented result.\n\nWith accents café.\n",
        kind,
        (Ref(scope, "source", "unit", "revision"),),
        ("extra",),
        origin,
    )
    scratch = root / "scratch"
    scratch.mkdir(exist_ok=True)
    publisher = Publisher(scratch, root / "publisher", scope)
    stem, _, _ = publisher.publish(page)
    filename = stem + ".md"
    return filename, (publisher.generated / filename).read_bytes()


@pytest.fixture
def setup(tmp_path):
    vault = tmp_path / "Synthetic Vault"
    (vault / ".obsidian").mkdir(parents=True)
    state = tmp_path / "private"
    state.mkdir(mode=0o700)
    pages = dict(
        [
            render(tmp_path, "test", "synthesis", "derived"),
            render(tmp_path, "another", "topic", "stock"),
        ]
    )
    return vault, RELATIVE, pages, state


def test_never_nest_a_delivery_inside_a_refreshable_chat_folder(setup):
    vault, _, pages, state = setup
    folder = vault / "aclarai"
    folder.mkdir()
    names = {"Index.md", "Chat-" + "a" * 16 + ".md"}
    for name in names:
        (folder / name).write_text("Keep me")
    with pytest.raises(Conflict, match="--folder Hindsight/Generated"):
        delivery.plan(*setup)
    alternate = vault, "Hindsight/Generated", pages, state
    key = delivery.plan(*alternate)["approval"]
    assert delivery.apply(*alternate, key)["changed"]
    assert delivery.rollback(vault, alternate[1], state, key)["changed"]
    assert {p.name for p in folder.iterdir()} == names
    assert all(p.read_text() == "Keep me" for p in folder.iterdir())


@pytest.mark.parametrize("existing", [False, True])
def test_cycle(setup, existing):
    vault, relative, pages, state = setup
    target = vault / relative
    unrelated = vault / "personal.md"
    unrelated.write_text("Not generated")
    if existing:
        target.parent.mkdir()
        (target.parent / "human.md").write_text("Another note")
    first = delivery.plan(*setup)
    key = first["approval"]
    assert first == {"approval": key, "pages": 2, "changed": False, "status": "planned"}
    assert not target.exists() and target.parent.exists() == existing
    assert not list(state.iterdir())
    assert delivery.plan(vault, relative, dict(reversed(pages.items())), state) == first

    result = delivery.apply(*setup, key)
    assert result == dict(first, status="applied", changed=True)
    assert {p.name: p.read_bytes() for p in target.iterdir()} == pages
    backup = state / "receipt" / "backup"
    assert {p.name: p.read_bytes() for p in backup.iterdir()} == pages
    assert all(p.stat().st_nlink == 1 for p in target.iterdir())
    assert {p.name for p in state.iterdir()} == {"receipt"}
    assert (
        delivery.apply(*setup, key)
        == delivery.plan(*setup)
        == dict(result, changed=False)
    )

    undone = delivery.rollback(vault, relative, state, key)
    assert undone == dict(result, status="rolled_back")
    assert not target.exists() and target.parent.exists() == existing
    assert delivery.rollback(vault, relative, state, key) == dict(undone, changed=False)
    with pytest.raises(Conflict):
        delivery.apply(*setup, key)
    assert unrelated.read_text() == "Not generated"
    if existing:
        assert (target.parent / "human.md").read_text() == "Another note"
    returned = state / "receipt" / "returned"
    assert {p.name: p.read_bytes() for p in returned.rglob("*.md")} == pages


@pytest.mark.parametrize(
    "value",
    [
        "",
        "/",
        "/tmp",
        "abc/../Generated",
        "a//Generated",
        "./Generated",
        ".obsidian",
        ".git/config",
        "Generated/",
        "a/b.",
        "a/b ",
        "a\\b",
        "~",
        "C:/folder",
        "nul",
        "COM8/something",
        "x\0y",
        "x\ny",
        "a/#notes",
    ],
)
def test_bad_relative(setup, value):
    vault, _, pages, state = setup
    with pytest.raises(Conflict):
        delivery.plan(vault, value, pages, state)


@pytest.mark.parametrize(
    "bad",
    [
        "relative",
        "marker",
        "marker-link",
        "vault-link",
        "parent-link",
        "state-link",
        "nested-state",
        "nested-vault",
        "same",
        "mode",
        "unowned-state",
        "unowned",
        "empty",
        "broken-link",
        "missing-state",
        "unsafe-prefix",
    ],
)
def test_unsafe_roots(setup, tmp_path, bad):
    vault, relative, pages, state = setup
    target = vault / relative
    if bad == "relative":
        state = Path("state")
    elif bad in ("marker", "marker-link"):
        marker = vault / ".obsidian"
        marker.rmdir()
        if bad == "marker-link":
            marker.symlink_to(state)
    elif bad in ("vault-link", "state-link"):
        link = tmp_path / "alias"
        if bad == "vault-link":
            link.symlink_to(vault)
            vault = link
        else:
            link.symlink_to(state)
            state = link
    elif bad == "unsafe-prefix":
        alias = tmp_path / "alias"
        alias.symlink_to(tmp_path)
        state = alias / state.name
    elif bad == "parent-link":
        target.parent.symlink_to(tmp_path)
    elif bad == "nested-state":
        state = vault / "state"
        state.mkdir(mode=0o700)
    elif bad == "nested-vault":
        vault = vault.rename(state / "nested")
    elif bad == "same":
        vault.chmod(0o700)
        state = vault
    elif bad == "mode":
        state.chmod(0o755)
    elif bad == "unowned-state":
        (state / "foreign").write_text("private")
    elif bad in ("unowned", "empty"):
        target.mkdir(parents=True)
        if bad == "unowned":
            for name, data in pages.items():
                (target / name).write_bytes(data)
    elif bad == "broken-link":
        target.parent.mkdir()
        target.symlink_to(tmp_path / "missing")
    elif bad == "missing-state":
        state.rmdir()
    with pytest.raises(Conflict):
        delivery.plan(vault, relative, pages, state)


@pytest.mark.parametrize(
    "bad",
    [
        "filename",
        "mixed-case",
        "not-bytes",
        "utf8",
        "body",
        "extra",
        "missing-tag",
        "bad-citations",
        "no-citations",
        "bad-kind",
        "bad-origin",
        "wrong-id",
        "empty",
        "mixed",
    ],
)
def test_reject_bad_pages(setup, tmp_path, bad):
    vault, relative, pages, state = setup
    name, data = pages.popitem()
    if bad == "filename":
        name = "../" + name
    elif bad == "mixed-case":
        name = name.upper()
    elif bad == "not-bytes":
        data = data.decode()
    elif bad == "utf8":
        data += b"\xff"
    elif bad == "body":
        data += b"not reviewed"
    elif bad == "extra":
        data = data.replace(b"\nid:", b"\nother: 3\nid:")
    elif bad == "missing-tag":
        data = data.replace(b"hindsight-generated", b"new")
    elif bad in ("bad-citations", "no-citations"):
        data = data.replace(
            data.split(b"\n")[7],
            b"citations: " + (b"[]" if bad == "no-citations" else b"[{}]"),
        )
    elif bad == "bad-kind":
        data = data.replace(b'"topic"', b'"invalid"')
    elif bad == "bad-origin":
        data = data.replace(b'"stock"', b'"other"')
    elif bad == "wrong-id":
        data = data.replace(name[:-3].encode(), b"other")
    elif bad == "mixed":
        name, data = render(tmp_path, "other", "subject", "derived", "other")
    pages[name] = data
    if bad == "empty":
        pages.clear()
    with pytest.raises(Conflict):
        delivery.plan(vault, relative, pages, state)


def test_bind_approval_to_set_and_target(setup, tmp_path):
    vault, relative, pages, state = setup
    key = delivery.plan(*setup)["approval"]
    second = tmp_path / "other"
    second.mkdir(mode=0o700)
    other = tmp_path / "other vault"
    (other / ".obsidian").mkdir(parents=True)
    altered = {
        name: data.replace(b"Synthetic", b"Changed") for name, data in pages.items()
    }
    for args in (
        (vault, relative, pages, state, None),
        (vault, relative, pages, second, key),
        (other, relative, pages, state, key),
        (vault, "Other", pages, state, key),
        (vault, relative, altered, state, key),
        (vault, relative, dict([next(iter(pages.items()))]), state, key),
    ):
        with pytest.raises(Conflict):
            delivery.apply(*args)
    (vault / relative).parent.mkdir()
    with pytest.raises(Conflict):
        delivery.apply(*setup, key)
    assert not list(state.iterdir())


@pytest.mark.parametrize(
    "edit",
    [
        "edit",
        "new",
        "sibling",
        "delete",
        "copy",
        "link",
        "folder",
        "symlink",
        "nested",
        "backup",
        "manifest",
        "wrong-approval",
    ],
)
def test_refuse_changed_data(setup, tmp_path, edit):
    vault, relative, pages, state = setup
    target = vault / relative
    key = delivery.plan(*setup)["approval"]
    delivery.apply(*setup, key)
    page = target / next(iter(pages))
    if edit == "edit":
        page.write_text("human edit")
    elif edit == "new":
        (target / "draft.md").write_text("human draft")
    elif edit == "sibling":
        (target.parent / "draft.md").write_text("human draft")
    elif edit == "delete":
        page.unlink()
    elif edit == "copy":
        page.rename(tmp_path / "elsewhere")
        page.write_bytes(pages[page.name])
        page.chmod(0o600)
    elif edit == "link":
        os.link(page, tmp_path / "extra")
    elif edit == "folder":
        target.rename(tmp_path / "old")
        target.mkdir()
    elif edit == "symlink":
        page.unlink()
        page.symlink_to(tmp_path / "sensitive")
    elif edit == "nested":
        (target / "hidden").symlink_to(tmp_path)
    elif edit == "backup":
        (state / "receipt" / "backup" / page.name).write_bytes(b"broken")
    elif edit == "manifest":
        record = state / "receipt" / "manifest.json"
        info = json.loads(record.read_bytes())
        info["files"][page.name] = "f" * 64
        record.write_text(canonical(info))
    elif edit == "wrong-approval":
        key = "0" * 64
    with pytest.raises(Conflict):
        delivery.rollback(vault, relative, state, key)
    with pytest.raises(Conflict):
        delivery.apply(*setup, key)
    assert target.exists()
    if edit == "edit":
        assert page.read_text() == "human edit"


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("move", ["receipt", "aclarai", "returned"])
def test_replay_interrupted_moves(setup, monkeypatch, move, when):
    vault, relative, pages, state = setup
    key = delivery.plan(*setup)["approval"]
    rename = delivery._move

    def interrupted(src, old, dst, new):
        if move == new and when == "before":
            raise KeyboardInterrupt
        rename(src, old, dst, new)
        if move == new and when == "after":
            raise KeyboardInterrupt

    undo = move == "returned"
    if undo:
        delivery.apply(*setup, key)

    def run():
        if undo:
            return delivery.rollback(vault, relative, state, key)
        return delivery.apply(*setup, key)

    with monkeypatch.context() as fault:
        fault.setattr(delivery, "_move", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run()
    target = vault / relative
    if target.exists():
        assert {p.name: p.read_bytes() for p in target.iterdir()} == pages
    else:
        assert not target.parent.exists()
    result = run()
    assert result["status"] == ("rolled_back" if undo else "applied")
    assert result["changed"] == (when == "before" or move == "receipt")
    assert target.exists() != undo


def test_failed_preparation_can_restart(setup, monkeypatch):
    vault, relative, _pages, state = setup
    key = delivery.plan(*setup)["approval"]
    write = delivery._write

    def interrupted(folder, name, data):
        write(folder, name, data[:2])
        raise OSError("interrupted write")

    with monkeypatch.context() as fault:
        fault.setattr(delivery, "_write", interrupted)
        with pytest.raises(Conflict):
            delivery.apply(*setup, key)
    assert not (vault / relative).parent.exists()
    assert not (state / "receipt").exists()
    assert delivery.apply(*setup, key)["changed"]


def test_exclusive_rename_does_not_overwrite_new_empty_folder(setup, monkeypatch):
    vault, relative, _pages, state = setup
    target = vault / relative
    key = delivery.plan(*setup)["approval"]
    rename = delivery._move
    foreign = []

    def raced(src, old, dst, new):
        if old == "prepared":
            target.parent.mkdir()
            foreign.append(target.parent.stat().st_ino)
        rename(src, old, dst, new)

    monkeypatch.setattr(delivery, "_move", raced)
    with pytest.raises(Conflict):
        delivery.apply(*setup, key)
    assert [target.parent.stat().st_ino] == foreign
    assert not target.exists()
    assert (state / "receipt" / "prepared").is_dir()


def test_concurrent_edit_during_rollback_is_preserved(setup, monkeypatch):
    vault, relative, pages, state = setup
    target = vault / relative
    key = delivery.plan(*setup)["approval"]
    delivery.apply(*setup, key)
    rename = delivery._move
    page = target / next(iter(pages))

    def raced(src, old, dst, new):
        if new == "returned":
            page.write_text("concurrent edit")
        rename(src, old, dst, new)

    monkeypatch.setattr(delivery, "_move", raced)
    with pytest.raises(Conflict):
        delivery.rollback(vault, relative, state, key)
    assert page.read_text() == "concurrent edit"


def test_no_vault_or_settings_scan(setup, monkeypatch):
    vault, relative, _pages, state = setup
    target = vault / relative
    target.parent.mkdir()
    (vault / ".obsidian" / "app.json").write_text("synthetic")
    (vault / "private.md").write_text("other note")
    skip = {p.stat().st_ino for p in (vault, vault / ".obsidian", target.parent)}
    original = os.listdir
    open_file = os.open

    def guarded_list(fd):
        assert os.fstat(fd).st_ino not in skip
        return original(fd)

    def guarded_open(name, *args, **kwargs):
        assert name not in ("app.json", "private.md")
        return open_file(name, *args, **kwargs)

    monkeypatch.setattr(os, "listdir", guarded_list)
    monkeypatch.setattr(os, "open", guarded_open)
    key = delivery.plan(*setup)["approval"]
    delivery.apply(*setup, key)
    delivery.rollback(vault, relative, state, key)


@pytest.mark.parametrize("changed", ["marker", "parent", "state"])
def test_no_promotion_if_location_changes_during_verification(
    setup, tmp_path, monkeypatch, changed
):
    vault, relative, _pages, state = setup
    target = vault / relative
    target.parent.mkdir()
    key = delivery.plan(*setup)["approval"]
    verify = delivery._verify

    def raced(*args):
        verify(*args)
        path = {
            "marker": vault / ".obsidian",
            "parent": target.parent,
            "state": state,
        }[changed]
        path.rename(tmp_path / "elsewhere")
        path.mkdir(mode=0o700)

    monkeypatch.setattr(delivery, "_verify", raced)
    with pytest.raises(Conflict):
        delivery.apply(*setup, key)
    assert not target.exists()
    assert not (tmp_path / "elsewhere" / target.name).exists()


def test_receipt_conflict_and_state_identity(setup, tmp_path):
    vault, relative, pages, state = setup
    target = vault / relative
    key = delivery.plan(*setup)["approval"]
    delivery.apply(*setup, key)
    second = tmp_path / "other"
    second.mkdir(mode=0o700)
    (state / "receipt").rename(second / "receipt")
    with pytest.raises(Conflict):
        delivery.rollback(vault, relative, second, key)
    with pytest.raises(Conflict):
        delivery.plan(*setup)
    assert target.is_dir()
    (second / "receipt").rename(state / "receipt")
    record = state / "receipt" / "manifest.json"
    content = json.loads(record.read_text())
    content["nodes"][next(iter(pages))] = None
    record.write_text(canonical(content))
    with pytest.raises(Conflict):
        delivery.rollback(vault, relative, state, key)
    assert target.is_dir()


def test_pure_renderer_matches_empty_workspace_and_nested_vault_is_protected(tmp_path):
    from aclarai_obsidian import render as page_bytes

    scope = Scope("hindsight", "test")
    page = Page(
        "sample",
        "Sample",
        "Synthetic page.",
        "topic",
        (Ref(scope, "doc", "unit", "r1"),),
    )
    name, data = page_bytes(scope, page)
    assert not list(tmp_path.iterdir())
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    pub = Publisher(scratch, tmp_path / "state", scope)
    pub.publish(page)
    assert (pub.generated / name).read_bytes() == data
    nested = scratch / "nested"
    (nested / ".obsidian").mkdir(parents=True)
    note = nested / "entry.md"
    note.write_text("keep this text")
    with pytest.raises(Conflict):
        pub.passages()
    assert note.read_text() == "keep this text"
