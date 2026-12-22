"""Disposable, receipt-backed folders. No iCloud account or user vault needed."""

import json
import os
import stat
import sys
import time
from types import SimpleNamespace

import pytest
from aclarai_contracts import Scope

from aclarai_obsidian import (
    GENERATED,
    Conflict,
    delivery,
    publish_library,
    publish_updates,
    render_updates,
    update_target,
)
from aclarai_obsidian.updates import FOLDER, INDEX


@pytest.fixture
def folder(tmp_path):
    root = tmp_path.resolve()
    vault = root / "notes"
    (vault / ".obsidian").mkdir(parents=True)
    state = root / "private"
    state.mkdir(mode=0o700)
    target = update_target(vault)

    def install(*, suspended=False, dry=False, refresh_only=True):
        data = render_updates(Scope("hindsight", "test"), (), suspended=suspended)
        return publish_updates(
            vault, data, state, target=target, dry_run=dry, refresh_only=refresh_only
        )

    assert install(refresh_only=False)["changed"]
    (receipt,) = state.glob("updates-vault-*.json")
    return vault / FOLDER / INDEX, receipt, install


def change_status(path):
    original = path.stat()
    # Some Linux filesystems give successive chmod calls the same timestamp.
    deadline = time.monotonic() + 2
    while True:
        path.chmod(0o400)
        path.chmod(0o600)
        current = path.stat()
        if current.st_ctime_ns > original.st_ctime_ns:
            break
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert current.st_mtime_ns == original.st_mtime_ns


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS UF_TRACKED")
def test_native_tracking_does_not_require_new_approval(folder):
    index, receipt, install = folder
    original = receipt.read_bytes()
    first = index.stat()
    os.chflags(index, getattr(stat, "UF_TRACKED", 0x40))
    assert index.stat().st_flags == 0x40
    assert index.stat().st_ctime_ns > first.st_ctime_ns
    assert index.stat().st_mtime_ns == first.st_mtime_ns
    assert install(dry=True)["action"] == "unchanged"
    assert install()["action"] == "unchanged"
    assert receipt.read_bytes() == original
    assert install(suspended=True)["action"] == "refresh"
    assert b"suspended" in index.read_bytes()
    assert install()["changed"]


def test_tracking_only_after_publication(folder, monkeypatch):
    index, receipt, install = folder
    before = receipt.read_bytes()
    change_status(index)
    with pytest.raises(Conflict):
        install(suspended=True)
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    assert install()["action"] == "unchanged"
    assert receipt.read_bytes() == before
    # The exact same status change is still a conflict for a strict receipt.
    prior = json.loads(before)["installed"]
    fd = os.open(index.parent.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(Conflict):
            delivery._verify(fd, FOLDER, [FOLDER], prior)
    finally:
        os.close(fd)
    assert install(suspended=True)["changed"]


@pytest.mark.parametrize(
    "change", ["bytes", "mtime", "mode", "size", "other", "linked", "replacement"]
)
def test_tracking_does_not_authorize_other_changes(folder, monkeypatch, change):
    index, receipt, install = folder
    old = index.stat()
    data = index.read_bytes()
    before = receipt.read_bytes()
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    if change == "bytes":
        index.write_bytes(b"!" + data[1:])
        os.utime(index, ns=(old.st_atime_ns, old.st_mtime_ns))
    elif change == "mtime":
        os.utime(index, ns=(old.st_atime_ns, old.st_mtime_ns + 2_000_000_000))
    elif change == "mode":
        index.chmod(0o644)
    elif change == "size":
        index.write_bytes(data + b"x")
        os.utime(index, ns=(old.st_atime_ns, old.st_mtime_ns))
    elif change == "other":
        (index.parent / "note.md").write_text("Unaffiliated")
    elif change == "linked":
        os.link(index, index.parent.parent / "mirror")
    else:
        index.rename(index.parent.parent / "retained.md")
        index.write_bytes(data)
        index.chmod(0o600)
        os.utime(index, ns=(old.st_atime_ns, old.st_mtime_ns))
    current = index.read_bytes()
    for dry in (True, False):
        with pytest.raises(Conflict):
            install(dry=dry, suspended=True)
    assert index.read_bytes() == current
    assert receipt.read_bytes() == before


def test_only_exact_tracking_flag_on_macos(monkeypatch):
    sample = SimpleNamespace(st_flags=0x40)
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "sys", SimpleNamespace(platform="linux"))
        assert not delivery._tracked(sample)
        patch.setattr(delivery, "sys", SimpleNamespace(platform="darwin"))
        assert delivery._tracked(sample)
        for flags in (0, 1, 0x41, 0x42, 0x44):
            assert not delivery._tracked(SimpleNamespace(st_flags=flags))


def test_private_reader_scratch_stays_strict(tmp_path, monkeypatch):
    scratch = tmp_path.resolve() / "scratch"
    scratch.mkdir()
    (scratch / ".aclarai-scratch").touch()
    state = tmp_path.resolve() / "state"
    state.mkdir(0o700)
    name = "ref-" + "a" * 32 + ".md"
    pages = {name: b"---\nPrivate scratch\n"}
    assert publish_library(scratch, pages, state)["changed"]
    change_status(scratch / GENERATED / name)
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    with pytest.raises(Conflict):
        publish_library(scratch, pages, state)


def test_interrupted_swap_rechecks_both_tracked_sets(folder, monkeypatch):
    from aclarai_obsidian import chat_publication

    index, _, install = folder
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    change_status(index)
    move = chat_publication._move

    def interrupt(*args, **kwargs):
        move(*args, **kwargs)
        change_status(index)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(chat_publication, "_move", interrupt)
        with pytest.raises(KeyboardInterrupt):
            install(suspended=True)
    assert install(suspended=True)["action"] == "unchanged"
    assert install()["action"] == "refresh"


def test_cannot_accept_a_change_during_read(folder, monkeypatch):
    index, _, install = folder
    change_status(index)
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    changed = False
    original = os.open

    def change_on_open(name, flags, *args, **kwargs):
        nonlocal changed
        fd = original(name, flags, *args, **kwargs)
        if name == INDEX:
            change_status(index)
            changed = True
        return fd

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", change_on_open)
        with pytest.raises(Conflict):
            install(dry=True)
    assert changed


def test_unguarded_private_stage_is_checked_before_move(folder, monkeypatch):
    from aclarai_obsidian import chat_publication

    index, receipt, install = folder
    before = index.read_bytes()
    original = chat_publication._prepare

    def alter(private, name, pages, files):
        pending = original(private, name, pages, files)
        change_status(receipt.parent / name / INDEX)
        return pending

    monkeypatch.setattr(chat_publication, "_prepare", alter)
    monkeypatch.setattr(delivery, "_tracked", lambda info: True)
    with pytest.raises(Conflict):
        install(suspended=True)
    assert index.read_bytes() == before
