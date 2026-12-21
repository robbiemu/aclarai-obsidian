"""A replaceable, explicitly owned view beside existing Obsidian notes."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from aclarai_contracts import Page, Scope

from . import _reference, basename, canonical, digest
from .chat_publication import _install
from .delivery import _directory, _exists, _identity, _require, _root, _safe, _validate

FOLDER = "Aclarai Updates"
INDEX = "Aclarai-Updates.md"
_NAME = re.compile(r"live-[a-f0-9]{32}\.md")
_LINK = re.compile(r"(?<!!)\[\[ref-([a-f0-9]{32})\|([^|\[\]\n]+)\]\]")
_HEADING = """---
tags: ["hindsight-generated"]
---
# Aclarai updates

"""
_PAUSED = "Updates are suspended. Check the private workspace before resuming.\n"
_EMPTY = "No eligible references in the last verified selection.\n"


def update_target(vault: Path) -> str:
    """Pin an existing vault and marker without reading any user notes."""
    with _safe(), ExitStack() as stack:
        _require(
            vault.is_absolute()
            and vault.name
            and vault.resolve() == vault
            and ".obsidian" not in vault.parts
            and not any(os.path.lexists(p / ".obsidian") for p in vault.parents),
            "use an existing physical Obsidian vault",
        )
        root, ancestors = _root(stack, vault)
        _require(
            _exists(root, ".obsidian") and not _exists(root, ".aclarai-scratch"),
            "expected an existing Obsidian vault, separate from scratch",
        )
        marker = _directory(stack, ".obsidian", root)
        return digest(canonical([str(vault), ancestors, _identity(os.fstat(marker))]))


def _index(pages, *, suspended=False):
    if not pages:
        return (_HEADING + (_PAUSED if suspended else _EMPTY)).encode()
    sections = {"subject": [], "topic": [], "concept": [], "synthesis": []}
    for name, data in pages.items():
        lines = data.decode().split("\n", 5)
        title = json.loads(lines[2].removeprefix("title: "))
        kind = json.loads(lines[3].removeprefix("kind: "))
        # Titles are plain labels, never Markdown supplied by the source.
        label = " ".join(re.sub(r"[^\w ,.'()—-]", " ", title).split()) or kind.title()
        sections[kind].append((label, name[:-3]))
    body = [
        _HEADING
        + "Generated from verified Hindsight evidence. Keep personal notes outside this folder."
    ]
    for kind, heading in (
        ("subject", "Subjects"),
        ("topic", "Topics"),
        ("concept", "Concepts"),
        ("synthesis", "Syntheses"),
    ):
        if items := sections[kind]:
            body.append(
                "## "
                + heading
                + "\n\n"
                + "\n".join(f"- [[{stem}|{label}]]" for label, stem in sorted(items))
            )
    return ("\n\n".join(body) + "\n").encode()


def render_updates(
    scope: Scope, pages: tuple[Page, ...], *, suspended: bool = False
) -> dict[str, bytes]:
    """Use a distinct namespace so links cannot point into a frozen delivery.

    The host validates the contents and citations of each group and the complete
    library before calling this function. Every managed link stays in this set.
    """
    _require(scope.provider == "hindsight" and not (suspended and pages))
    targets = {basename(scope, page) for page in pages}
    _require(len(targets) == len(pages), "duplicate update page")

    def qualify(match):
        _require("ref-" + match[1] in targets, "missing update link")
        return "[[live-" + match[1] + "|" + match[2] + "]]"

    result = {}
    for page in pages:
        body = _LINK.sub(qualify, page.body)
        _require("[[ref-" not in body and "[[generated:" not in body)
        stem, _, text = _reference(scope, replace(page, body=body), updates=True)
        result[stem + ".md"] = text.encode()
    if result:
        _validate(result, pattern=_NAME)
    result[INDEX] = _index(result, suspended=suspended)
    return result


def publish_updates(
    vault: Path,
    pages: dict[str, bytes],
    state: Path,
    *,
    target: str,
    dry_run: bool = True,
    guard: Callable[[], None] | None = None,
    refresh_only: bool = False,
) -> dict:
    """Check the receipt and host approval before each atomic create or refresh."""

    def verify_target():
        _require(update_target(vault) == target, "destination identity changed")

    def recheck():
        if guard is not None:
            guard()
        verify_target()

    verify_target()
    references = {n: b for n, b in pages.items() if n != INDEX}
    if references:
        _validate(references, pattern=_NAME)
    _require(
        pages.get(INDEX) == _index(references)
        or not references
        and pages.get(INDEX) == _index({}, suspended=True),
        "missing or altered update index",
    )
    result = _install(
        vault,
        state,
        pages,
        folder=FOLDER,
        prefix="updates",
        dry_run=dry_run,
        before_swap=recheck,
        existing_only=True,
        refresh_only=refresh_only,
    )
    return {**result, "index": f"{FOLDER}/{INDEX}"}
