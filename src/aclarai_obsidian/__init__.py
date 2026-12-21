"""Local, review-only publication. The host serializes writers per scratch vault."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from contextlib import ExitStack
from difflib import unified_diff
from pathlib import Path
from secrets import token_hex

from aclarai_contracts import EditGroup, Page, Passage, Scope, from_dict, to_dict

API_VERSION = 1
GENERATED = "Aclarai Generated"
ANNOTATION = "<!-- aclarai:review "


class Conflict(ValueError):
    """An operation requires renewed human review."""


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def canonical(obj):
    return json.dumps(
        to_dict(obj),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def basename(scope: Scope, page: Page):
    return "ref-" + digest(canonical([scope, page.origin, page.id]))[:32]


def _read(path):
    return path.read_bytes().decode("utf-8")


def atomic_file(state: Path, path: Path, text: str, expected: str | None):
    """Stage outside the vault, sync, and check for a conflicting save before rename."""
    from .delivery import _directory, _exists, _private, _require, _root, _safe

    with _safe(), ExitStack() as stack:
        # Use directory handles for creation *and* commit. A substituted
        # staging symlink must never receive private bytes, even briefly.
        private, _ = _root(stack, state.absolute())
        _private(private)
        stage = _directory(
            stack, "stage", private, create=not _exists(private, "stage")
        )
        _private(stage)
        dest, _ = _root(stack, path.absolute().parent)
        name = ".writing-" + token_hex(16)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(name, flags, 0o600, dir_fd=stage)
        try:
            with os.fdopen(fd, "wb") as tmp:
                tmp.write(text.encode())
                tmp.flush()
                os.fsync(tmp.fileno())
                if expected is not None:
                    read = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    with os.fdopen(os.open(path.name, read, dir_fd=dest), "rb") as old:
                        info = os.fstat(old.fileno())
                        _require(
                            stat.S_ISREG(info.st_mode)
                            and info.st_nlink == 1
                            and old.read() == expected.encode(),
                            "file changed during operation",
                        )
                        os.fchmod(tmp.fileno(), info.st_mode & 0o777)
            if expected is None:
                _require(not _exists(dest, path.name), "file changed during operation")
                os.link(name, path.name, src_dir_fd=stage, dst_dir_fd=dest)
            else:
                os.replace(name, path.name, src_dir_fd=stage, dst_dir_fd=dest)
            os.fsync(dest)
        finally:
            if _exists(stage, name):
                os.unlink(name, dir_fd=stage)
            os.fsync(stage)


def paragraphs(path, text):
    """Exclude front matter, fenced code, headings, generated files and annotations."""
    if any(
        tag in text.casefold() for tag in ("hindsight-generated", "aclarai-generated")
    ):
        return
    title = Path(path).stem
    front = re.match(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    start = front.end() if front else 0
    revision = digest(text)
    cursor = start
    fence = None
    block = None
    for line in text[start:].splitlines(keepends=True) + [""]:
        bare = line.strip()
        code = bare.startswith(("```", "~~~"))
        if (
            not bare
            or code
            or fence
            or bare.startswith(("#", ">", "<!--"))
            or line.startswith(("    ", "\t"))
        ):
            if block is not None:
                chunk = text[block:cursor].rstrip()
                if (
                    chunk
                    and ANNOTATION not in chunk
                    and not text[cursor:].lstrip().startswith(ANNOTATION)
                ):
                    yield Passage(
                        str(path), revision, chunk, block, block + len(chunk), title
                    )
                block = None
            if code:
                fence = None if bare.startswith(fence or " ") else (fence or bare[:3])
        elif block is None:
            block = cursor
        cursor += len(line)


def _span(current, part):
    if not part.text or part.start < 0 or part.end != part.start + len(part.text):
        raise Conflict("invalid span")
    if digest(current) == part.revision:
        if current[part.start : part.end] != part.text:
            raise Conflict("target differs from base")
        return part.start
    # Rebase only on a unique unchanged paragraph, never just a substring.
    matches = [p.start for p in paragraphs(part.path, current) if p.text == part.text]
    if len(matches) != 1:
        raise Conflict("support or target changed or ambiguous")
    return matches[0]


def _reference(scope: Scope, page: Page, *, updates=False):
    if (
        page.kind not in {"synthesis", "concept", "subject", "topic"}
        or page.origin not in {"stock", "derived"}
        or not page.id.strip()
        or not page.body.strip()
        or re.fullmatch(
            r"(?is)\s*(?:placeholder|todo|pending|tbd|loading|coming soon|no content)[ .…!]*",
            page.body,
        )
        or not page.citations
        or any(c.scope != scope for c in page.citations)
    ):
        raise Conflict("invalid reference")
    stem = basename(scope, page)
    if updates:
        stem = "live-" + stem.removeprefix("ref-")
    meta = {
        "id": stem,
        "title": page.title,
        "kind": page.kind,
        "origin": page.origin,
        "tags": sorted(
            set(page.tags)
            | {
                "hindsight-generated"
                if scope.provider == "hindsight"
                else "aclarai-generated"
            }
        ),
        "body_sha256": digest(page.body),
        "citations": to_dict(page.citations),
    }
    text = (
        "---\n"
        + "".join(f"{key}: {canonical(value)}\n" for key, value in meta.items())
        + "---\n\n"
        + page.body
    )
    return stem, meta, text


def render(scope: Scope, page: Page) -> tuple[str, bytes]:
    """Render a verified page exactly as publish would for an empty workspace."""
    stem, _, text = _reference(scope, page)
    return stem + ".md", text.encode("utf-8")


class Publisher:
    def __init__(self, vault, state, scope, *, private_references=False):
        self.vault = Path(vault).resolve(strict=True)
        self.state = Path(state).resolve()
        self.scope = scope
        if (
            self.vault.is_relative_to(self.state)
            or self.state.is_relative_to(self.vault)
            or (self.vault / ".obsidian").exists()
        ):
            raise Conflict("use separate state and a disposable scratch directory")
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.vault.stat().st_dev != self.state.stat().st_dev:
            raise Conflict("stage and scratch vault must share one filesystem")
        self.library = self.vault / GENERATED
        self.generated = (
            self.state / "references" if private_references else self.library
        )
        if self.generated.is_symlink():
            raise Conflict("unsafe generated directory")
        self.generated.mkdir(mode=0o700, exist_ok=True)
        self.recover()

    def _target(self, name):
        path = self.vault / name
        if (
            Path(name).is_absolute()
            or path.suffix != ".md"
            or any(p.startswith(".") for p in Path(name).parts)
            or path.resolve() != path
            or not path.is_relative_to(self.vault)
            or any(os.path.lexists(parent / ".obsidian") for parent in path.parents)
            or path.is_relative_to(self.generated)
            or path.is_relative_to(self.library)
            or not path.is_file()
            or path.stat().st_nlink != 1
        ):
            raise Conflict("unsafe or missing note")
        return path

    def passages(self):
        items = []
        for p in sorted(self.vault.rglob("*.md")):
            name = p.relative_to(self.vault)
            if (
                p.is_relative_to(self.generated)
                or p.is_relative_to(self.library)
                or any(s.startswith(".") for s in name.parts)
            ):
                continue
            items.extend(paragraphs(name, _read(self._target(name))))
        return tuple(items)

    def _save(self, name, obj):
        path = self.state / name
        atomic_file(
            self.state, path, canonical(obj), _read(path) if path.exists() else None
        )

    def _load(self, name):
        path = self.state / name
        return json.loads(_read(path)) if path.is_file() else None

    def publish(self, page: Page, *, preflight=False):
        """Returns the basename, changed flag and fingerprint of the published bytes."""
        stem, meta, text = _reference(self.scope, page)
        path = self.generated / (stem + ".md")
        if self.generated.resolve() != self.generated or path.is_symlink():
            raise Conflict("unsafe destination")
        name = stem + ".json"
        old = self._load(name) or {}
        current = _read(path) if path.exists() else None
        before = digest(current) if current is not None else None
        # Reconcile a crash between replacement and receipt. Never take over a foreign file.
        if before and before not in {old.get("installed"), old.get("intent")}:
            raise Conflict("manual edit to generated reference")
        if preflight:
            return
        signature = digest(canonical({k: v for k, v in meta.items() if k != "title"}))
        if before and before == old.get("intent") and signature == old.get("signature"):
            if before != old.get("installed"):
                self._save(name, dict(old, installed=before))
            return stem, False, before
        after = digest(text)
        self._save(name, {"signature": signature, "installed": before, "intent": after})
        atomic_file(self.state, path, text, current)
        self._save(name, {"signature": signature, "installed": after, "intent": after})
        return stem, True, after

    def _changes(self, group: EditGroup):
        if (
            not group.edits
            or group.status != "pending"
            or any(
                not e.citations
                or not e.replacement.strip()
                or e.replacement == e.target.text
                or any(c.scope != self.scope for c in e.citations)
                for e in group.edits
            )
        ):
            raise Conflict("unreviewable edit")
        replacements = defaultdict(list)
        originals = {}
        for edit in group.edits:
            for part in (*edit.supporting, edit.target):
                if part.path not in originals:
                    originals[part.path] = _read(self._target(part.path))
                pos = _span(originals[part.path], part)
            new = edit.replacement + " " + ANNOTATION + digest(group.id)[:20] + " -->"
            replacements[part.path].append((pos, part.text, new))
        out = {}
        for name, changes in replacements.items():
            text = originals[name]
            lower = len(text)
            for i, old, new in sorted(changes, reverse=True):
                if i + len(old) > lower:
                    raise Conflict("overlapping targets")
                text = text[:i] + new + text[i + len(old) :]
                lower = i
            out[name] = {"before": originals[name], "after": text, "changes": changes}
        return out

    def review(self, group):
        files = self._changes(group)
        diff = "".join(
            "".join(
                line
                if line.endswith("\n")
                else line + "\n\\ No newline at end of file\n"
                for line in unified_diff(
                    f["before"].splitlines(keepends=True),
                    f["after"].splitlines(keepends=True),
                    fromfile="a/" + path,
                    tofile="b/" + path,
                )
            )
            for path, f in files.items()
        )
        return {
            "group": to_dict(group),
            "diff": diff,
            "approval": digest(canonical(group)),
        }

    def _write_group(self, name, record):
        # Backups and intention are durable before the first note is touched.
        self._save(name, record)
        try:
            for path, change in record["files"].items():
                atomic_file(
                    self.state, self._target(path), change["after"], change["before"]
                )
        except BaseException:
            self.recover()
            raise
        record["state"] = "applied" if record["operation"] == "apply" else "rolled_back"
        self._save(name, record)
        return record["state"]

    def apply(self, group, approval, verify):
        if approval != digest(canonical(group)):
            raise Conflict("explicit approval does not match proposal")
        name = "edit-" + approval + ".json"
        previous = self._load(name)
        if previous and previous["state"] != "aborted":
            return previous["state"]
        files = self._changes(group)
        if not verify(
            tuple(dict.fromkeys(c for e in group.edits for c in e.citations))
        ):
            raise Conflict("citation verification failed")
        if self._changes(group) != files:
            raise Conflict("target changed during verification")
        return self._write_group(
            name,
            {
                "operation": "apply",
                "state": "writing",
                "files": files,
                "group": to_dict(group),
            },
        )

    def rollback(self, approval):
        if not re.fullmatch("[0-9a-f]{64}", approval):
            raise Conflict("invalid approval")
        name = "edit-" + approval + ".json"
        record = self._load(name)
        if not record or record["state"] != "applied":
            if record and record["state"] == "rolled_back":
                return record["state"]
            raise Conflict("no such applied group")
        files = {}
        for path, f in record["files"].items():
            current = text = _read(self._target(path))
            for _, old, new in f["changes"]:
                if text.count(new) != 1:
                    raise Conflict("applied passage changed or ambiguous")
                text = text.replace(new, old, 1)
            files[path] = {"before": current, "after": text}
        return self._write_group(
            name,
            {
                "operation": "rollback",
                "state": "writing",
                "files": files,
                "original": record,
            },
        )

    def recover(self):
        for p in self.state.glob("edit-*.json"):
            record = self._load(p.name)
            if record["state"] != "writing":
                continue
            # A partial transaction is compensated only over exact bytes.
            current = {path: _read(self._target(path)) for path in record["files"]}
            if all(current[path] == f["after"] for path, f in record["files"].items()):
                record["state"] = (
                    "applied" if record["operation"] == "apply" else "rolled_back"
                )
            else:
                for path, f in record["files"].items():
                    if current[path] == f["after"]:
                        atomic_file(
                            self.state, self._target(path), f["before"], f["after"]
                        )
                    elif current[path] != f["before"]:
                        raise Conflict(
                            "interrupted grouped write overlaps human changes"
                        )
                record = record.get("original") or dict(record, state="aborted")
            self._save(p.name, record)

    def intact(self, approval):
        record = self._load("edit-" + approval + ".json")
        try:
            return all(
                _read(self._target(path)).count(new) == 1
                for path, entry in record["files"].items()
                for _, _, new in entry["changes"]
            )
        except (OSError, Conflict):
            return False

    def withdrawn(self, group):
        approval = digest(canonical(group))
        return (self._load("edit-" + approval + ".json") or {}).get(
            "state"
        ) == "rolled_back"

    def history(self):
        for path in self.state.glob("edit-*.json"):
            record = self._load(path.name)
            if record["state"] == "applied":
                yield path.stem[5:], from_dict(EditGroup, record["group"])


# These use the same descriptor-based delivery primitives and conflict type.
from .chat_publication import publish_chats as publish_chats
from .chat_publication import publish_library as publish_library
from .chats import render_chats as render_chats
from .updates import publish_updates as publish_updates
from .updates import render_updates as render_updates
from .updates import update_target as update_target
