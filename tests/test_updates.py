"""The opt-in view owns one folder. All paths and pages here are synthetic."""

import re
from dataclasses import replace

import pytest
from aclarai_contracts import Page, Ref, Scope

from aclarai_obsidian import (
    Conflict,
    basename,
    chat_publication,
    publish_updates,
    render_updates,
    update_target,
)
from aclarai_obsidian.updates import FOLDER, INDEX

SCOPE = Scope("hindsight", "study")
SOURCE = Page(
    "study",
    "Infiltration",
    "A second filter drains more slowly.",
    "synthesis",
    (Ref(SCOPE, "rain", "trial", "a"),),
    (),
    "derived",
)
TOPIC = replace(
    SOURCE,
    id="topic",
    title="Drainage [study]",
    kind="topic",
    body="Read [[" + basename(SCOPE, SOURCE) + "|the trial]].",
)


@pytest.fixture
def destination(tmp_path):
    root = tmp_path.resolve()
    vault = root / "notes"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / "aclarai" / "Generated").mkdir(parents=True)
    legacy = vault / "aclarai" / "Generated" / (basename(SCOPE, SOURCE) + ".md")
    legacy.write_bytes(b"earlier delivery")
    (vault / "personal.md").write_bytes(b"untouched")
    state = root / "private"
    state.mkdir(0o700)
    target = update_target(vault)

    def install(records=(SOURCE, TOPIC), *, dry=False, suspended=False, guard=None):
        data = render_updates(SCOPE, records, suspended=suspended)
        return publish_updates(
            vault, data, state, target=target, dry_run=dry, guard=guard
        )

    yield vault, state, install
    assert legacy.read_bytes() == b"earlier delivery"
    assert (vault / "personal.md").read_bytes() == b"untouched"


def test_preview_renames_links_and_replaces_only_owned_bytes(destination):
    vault, state, install = destination
    root = vault / FOLDER
    assert install(dry=True)["action"] == "create"
    assert not root.exists() and not list(state.iterdir())
    assert install()["changed"]
    pages = {p.stem: p.read_text() for p in root.iterdir()}
    assert len(pages) == 3 and "## Topics" in (root / INDEX).read_text()
    for data in pages.values():
        assert "hindsight-generated" in data and "ref-" not in data
        for link in re.findall(r"\[\[([^|]+)\|", data):
            assert link in pages and link.startswith("live-")
    assert install()["action"] == "unchanged"
    assert install((SOURCE,))["action"] == "refresh"
    assert len(list(root.iterdir())) == 2
    assert install(())["changed"] and "No eligible" in (root / INDEX).read_text()
    assert install((), suspended=True)["changed"]
    assert "suspended" in (root / INDEX).read_text()
    assert all(p.name == INDEX for p in root.iterdir())
    assert install()["changed"]


@pytest.mark.parametrize(
    "change", ["added", "edited", "missing", "alias", "replaced", "marker"]
)
def test_manual_edits_and_target_replacement_block_refresh(destination, change):
    vault, _, install = destination
    root = vault / FOLDER
    install()
    index = root / INDEX
    if change == "added":
        (root / "keep.md").write_bytes(b"my notes")
    elif change == "edited":
        index.write_text("personal annotation")
    elif change == "missing":
        index.unlink()
    elif change == "alias":
        index.unlink()
        index.symlink_to(vault / "personal.md")
    elif change == "replaced":
        prior = vault / "old"
        root.rename(prior)
        root.mkdir()
        for p in prior.iterdir():
            (root / p.name).write_bytes(p.read_bytes())
    else:
        (vault / ".obsidian").rename(vault / ".old")
        (vault / ".obsidian").mkdir()
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    with pytest.raises(Conflict):
        install(())
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}


def test_stop_checked_before_swap_and_recover_after_interruption(
    destination, monkeypatch
):
    vault, _, install = destination
    install()
    original = (vault / FOLDER / INDEX).read_bytes()

    def stop():
        raise ValueError("stopped")

    with pytest.raises(Conflict):
        install((), guard=stop)
    assert (vault / FOLDER / INDEX).read_bytes() == original
    move = chat_publication._move

    def interrupted(*args, **kwargs):
        move(*args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(chat_publication, "_move", interrupted)
        with pytest.raises(KeyboardInterrupt):
            install((SOURCE,))
    assert install((SOURCE,))["action"] == "unchanged"
    assert install()["action"] == "refresh"


def test_never_adopt_an_unmarked_or_existing_folder(destination):
    vault, _, install = destination
    (vault / FOLDER).mkdir()
    with pytest.raises(Conflict):
        install()
    (vault / ".obsidian").rename(vault / ".backup")
    with pytest.raises(Conflict):
        update_target(vault)
    with pytest.raises(Conflict):
        render_updates(SCOPE, (TOPIC,))
