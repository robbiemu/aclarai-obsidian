"""Single-set Obsidian delivery. The host serializes writers and verifies provenance.

Only a missing subtree can be installed. Its location (prepared, in the vault,
or returned) records the transaction state, so a process exit after either
rename requires no repair of a separate status flag. Never overwrite a name.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex

from aclarai_contracts import Ref, from_dict

from . import Conflict, canonical, digest

_NAME = re.compile(r"ref-[0-9a-f]{32}\.md")
_FIELDS = ("id", "title", "kind", "origin", "tags", "body_sha256", "citations")


def _require(ok, reason="invalid or changed delivery"):
    if not ok:
        raise Conflict(reason)


def _validate(pages, *, pattern=_NAME):
    _require(isinstance(pages, Mapping) and pages, "missing generated pages")
    pages = dict(pages)
    scopes = set()
    for name, data in pages.items():
        _require(type(name) is str and pattern.fullmatch(name) and type(data) is bytes)
        front, sep, body = data.decode("utf-8").partition("\n---\n\n")
        _require(sep and body.strip() and "\0" not in body)
        lines = front.split("\n")
        _require(lines[0] == "---" and len(lines) == len(_FIELDS) + 1)
        meta = {}
        for key, line in zip(_FIELDS, lines[1:], strict=True):
            value = json.loads(line.removeprefix(key + ": "))
            _require(line == f"{key}: {canonical(value)}")
            meta[key] = value
        tags = meta["tags"]
        _require(
            meta["id"] == name[:-3]
            and isinstance(meta["title"], str)
            and meta["kind"] in {"synthesis", "concept", "subject", "topic"}
            and meta["origin"] in {"stock", "derived"}
            and isinstance(tags, list)
            and all(isinstance(tag, str) for tag in tags)
            and sorted(set(tags)) == tags
            and "hindsight-generated" in tags
            and meta["body_sha256"] == digest(body)
            and meta["citations"]
            and not re.fullmatch(
                r"(?is)\s*(?:placeholder|todo|pending|tbd|loading|coming soon|no content)[ .…!]*",
                body,
            ),
            "invalid generated reference",
        )
        refs = from_dict(tuple[Ref, ...], meta["citations"])
        _require(canonical(refs) == canonical(meta["citations"]))
        scopes.update(ref.scope for ref in refs)
    _require(len(scopes) == 1, "mixed or missing citation scope")
    return pages


def _parts(relative):
    _require(type(relative) is str)
    parts = relative.split("/")
    for name in parts:
        _require(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,254}", name)
            and not name.endswith(" ")
            and not re.fullmatch(r"(?i)con|prn|aux|nul|(?:com|lpt)[0-9]", name),
            "invalid delivery folder",
        )
    return parts


def _identity(info):
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]


def _directory(stack, name, parent=None, *, create=False):
    if create:
        os.mkdir(name, 0o700, dir_fd=parent)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def _root(stack, path):
    _require(isinstance(path, Path) and path.anchor == "/" and ".." not in path.parts)
    ids = []
    fd = None
    for part in path.parts:
        fd = _directory(stack, part, fd)
        ids.append(_identity(os.fstat(fd)))
    return fd, ids


def _private(fd):
    info = os.fstat(fd)
    _require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700)


def _exists(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _write(folder, name, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=folder), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def _tracked(info):
    # Python 3.11 and 3.12 lack the name for the Darwin UF_TRACKED flag.
    return sys.platform == "darwin" and getattr(info, "st_flags", None) == getattr(
        stat, "UF_TRACKED", 0x40
    )


def _read(folder, name, expected=None, *, allow_tracking=False):
    def fingerprint(info):
        _require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o600,
            "unsafe delivery file",
        )
        return [*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns]

    info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    before = fingerprint(info)
    if expected is not None and before != expected:
        # iCloud can mark a published file as tracked after the directory move.
        # Only a later ctime can differ. Keep both in-read comparisons strict.
        # _verify also checks the original SHA-256 before accepting these bytes.
        _require(
            allow_tracking
            and _tracked(info)
            and before[:-1] == expected[:-1]
            and type(expected[-1]) is int
            and before[-1] > expected[-1]
        )
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=folder), "rb") as file:
        _require(fingerprint(os.fstat(file.fileno())) == before)
        data = file.read()
        _require(fingerprint(os.fstat(file.fileno())) == before)
    return data, before


def _move(src, old, dst, new, *, exchange=False):
    """Use exclusive rename for a new folder or an atomic swap for two owned sets."""
    libc = ctypes.CDLL(None)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 2 if exchange else 4  # SWAP / EXCL
    elif sys.platform == "linux":
        rename, flag = libc.renameat2, 2 if exchange else 1  # EXCHANGE / NOREPLACE
    else:
        raise Conflict("exclusive rename unavailable")
    if rename(src, os.fsencode(old), dst, os.fsencode(new), flag):
        raise Conflict("exclusive directory move failed")


def _verify(parent, name, suffix, manifest, *, allow_tracking=False):
    """Check the identity of each owned directory before enumerating it."""
    with ExitStack() as stack:
        names = [name, *suffix[1:]]
        for i, (part, expected) in enumerate(zip(names, manifest["dirs"], strict=True)):
            parent = _directory(stack, part, parent)
            _require(_identity(os.fstat(parent)) == expected)
            _private(parent)
            children = [names[i + 1]] if i + 1 < len(names) else manifest["files"]
            _require(
                set(os.listdir(parent)) == set(children), "delivery contents changed"
            )
        for filename, sha in manifest["files"].items():
            data, _ = _read(
                parent,
                filename,
                manifest["nodes"][filename],
                allow_tracking=allow_tracking,
            )
            _require(hashlib.sha256(data).hexdigest() == sha)


@dataclass
class _Target:
    state: int
    parent: int
    suffix: list[str]
    files: dict[str, str]
    approval: str
    receipt: int | None = None
    manifest: dict | None = None
    status: str = "planned"

    def summary(self, changed=False):
        return {
            "approval": self.approval,
            "pages": len(self.files),
            "status": self.status,
            "changed": changed,
        }

    def prepare(self, pages):
        # Before this receipt is promoted, an interrupted preparation is inert.
        temporary = ".preparing-" + token_hex(16)
        with ExitStack() as stack:
            root = _directory(stack, temporary, self.state, create=True)
            backup = _directory(stack, "backup", root, create=True)
            folders = []
            current = root
            for part in ["prepared", *self.suffix[1:]]:
                current = _directory(stack, part, current, create=True)
                folders.append(current)
            nodes = {}
            for filename, data in pages.items():
                _write(backup, filename, data)
                _write(current, filename, data)
                nodes[filename] = _read(current, filename)[1]
            record = {
                "approval": self.approval,
                "files": self.files,
                "dirs": [_identity(os.fstat(fd)) for fd in folders],
                "nodes": nodes,
            }
            record["checksum"] = digest(canonical(record))
            _write(root, "manifest.json", canonical(record).encode())
            for fd in [backup, *reversed(folders), root]:
                os.fsync(fd)
            _move(self.state, temporary, self.state, "receipt")
            os.fsync(self.state)

    def transfer(self, undo):
        folder = self.suffix[0]
        if undo:
            _move(self.parent, folder, self.receipt, "returned")
            try:
                _verify(self.receipt, "returned", self.suffix, self.manifest)
            except BaseException:
                # A last-moment save or swap must not silently remove human work.
                _move(self.receipt, "returned", self.parent, folder)
                raise
        else:
            _move(self.receipt, "prepared", self.parent, folder)
        os.fsync(self.parent)
        os.fsync(self.receipt)


def _inspect(stack, vault, relative, pages, state, approval):
    parts = _parts(relative)
    root, vault_ids = _root(stack, vault)
    private, state_ids = _root(stack, state)
    _private(private)
    _require(
        vault_ids[-1] not in state_ids
        and state_ids[-1] not in vault_ids
        and vault_ids[-1][0] == state_ids[-1][0],
        "state must be separate and on the same filesystem",
    )
    marker = _identity(os.fstat(_directory(stack, ".obsidian", root)))
    receipt = manifest = None
    for name in os.listdir(private):
        if name == "receipt":
            receipt = _directory(stack, name, private)
            _private(receipt)
        else:
            _require(
                re.fullmatch(r"\.preparing-[a-f0-9]{32}", name), "unexpected state"
            )
            _private(_directory(stack, name, private))
    files = None
    if pages is not None:
        files = {name: hashlib.sha256(data).hexdigest() for name, data in pages.items()}
    if receipt is not None:
        raw, _ = _read(receipt, "manifest.json")
        manifest = json.loads(raw)
        _require(canonical(manifest).encode() == raw)
        checksum = manifest.pop("checksum")
        _require(checksum == digest(canonical(manifest)), "damaged delivery manifest")
        _require(
            files is None or manifest["files"] == files, "another set was approved"
        )
        files = manifest["files"]
        _require(
            files
            and all(
                _NAME.fullmatch(n) and re.fullmatch("[a-f0-9]{64}", h)
                for n, h in files.items()
            )
            and set(manifest["nodes"]) == set(files)
            and all(manifest["nodes"].values())
            and 1 <= len(manifest["dirs"]) <= len(parts)
        )
    _require(files, "no delivery to roll back")

    parent, parents = root, []
    limit = len(parts) - (len(manifest["dirs"]) if manifest else 1)
    for name in parts[:limit]:
        if manifest is None and not _exists(parent, name):
            break
        parent = _directory(stack, name, parent)
        identity = _identity(os.fstat(parent))
        _require(identity[0] == state_ids[-1][0])
        # The legacy default can point inside a refreshable chat collection.
        # Inspect directory metadata only and keep existing receipts usable.
        if (
            not parents
            and manifest is None
            and name.casefold() == "aclarai"
            and _exists(parent, "Index.md")
            and any(
                re.fullmatch(r"Chat-[a-f0-9]{16}\.md", n) for n in os.listdir(parent)
            )
        ):
            raise Conflict(
                "keep chat output separate, use --folder Hindsight/Generated"
            )
        parents.append(identity)
    suffix = parts[len(parents) :]
    key = digest(
        canonical(
            [
                "aclarai-delivery-v1",
                str(vault),
                vault_ids[-1],
                marker,
                relative,
                parents,
                str(state),
                state_ids[-1],
                files,
            ]
        )
    )
    _require(approval is None or approval == key, "approval mismatch")
    target = _Target(private, parent, suffix, files, key, receipt, manifest)
    if receipt is None:
        _require(not _exists(parent, suffix[0]), "destination already exists")
        return target

    _require(manifest["approval"] == key)
    backup = _directory(stack, "backup", receipt)
    _private(backup)
    _require(set(os.listdir(backup)) == set(files))
    for name, sha in files.items():
        _require(hashlib.sha256(_read(backup, name)[0]).hexdigest() == sha)
    entries = set(os.listdir(receipt)) - {"manifest.json", "backup"}
    if not entries:
        _verify(parent, suffix[0], suffix, manifest)
        target.status = "applied"
    else:
        _require(
            entries in ({"prepared"}, {"returned"}) and not _exists(parent, suffix[0])
        )
        location = entries.pop()
        _verify(receipt, location, suffix, manifest)
        target.status = "prepared" if location == "prepared" else "rolled_back"

    # A pinned fd stays valid even if a parent is renamed out of the vault.
    # Recheck the attachment of both endpoints after hashing all files.
    with ExitStack() as check:
        current, ids = _root(check, vault)
        _require(ids == vault_ids)
        _require(_identity(os.fstat(_directory(check, ".obsidian", current))) == marker)
        for part, expected in zip(parts[:limit], parents, strict=True):
            current = _directory(check, part, current)
            _require(_identity(os.fstat(current)) == expected)
        private, ids = _root(check, state)
        _require(ids == state_ids)
        _private(private)
        active = _directory(check, "receipt", private)
        _require(os.path.samestat(os.fstat(active), os.fstat(receipt)))
    return target


@contextmanager
def _safe():
    try:
        yield
    except Conflict:
        raise
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        raise Conflict("unsafe path, invalid page or damaged delivery state") from None


def plan(vault: Path, relative: str, pages: Mapping[str, bytes], state: Path) -> dict:
    """Read-only. State is an existing dedicated private directory outside the vault."""
    with _safe(), ExitStack() as stack:
        return _inspect(stack, vault, relative, _validate(pages), state, None).summary()


def _run(vault, relative, pages, state, approval, undo):
    _require(type(approval) is str and re.fullmatch("[0-9a-f]{64}", approval))
    desired = "rolled_back" if undo else "applied"

    @contextmanager
    def inspect():
        with ExitStack() as stack:
            yield _inspect(stack, vault, relative, pages, state, approval)

    with inspect() as target:
        if target.status == desired:
            return target.summary()
        if target.status == "planned" and not undo:
            target.prepare(pages)
        else:
            _require(target.status == ("applied" if undo else "prepared"))
            target.transfer(undo)
    if target.status == "planned":
        # Reopen all paths. Preparation may have taken long enough for the
        # destination, vault, marker or state to have changed underneath us.
        with inspect() as prepared:
            _require(prepared.status == "prepared")
            prepared.transfer(False)
    with inspect() as result:
        _require(result.status == desired, "delivery changed during transfer")
        return result.summary(changed=True)


def apply(
    vault: Path, relative: str, pages: Mapping[str, bytes], state: Path, approval: str
) -> dict:
    """Publish exactly the approved set or verify its existing installation."""
    with _safe():
        return _run(vault, relative, _validate(pages), state, approval, False)


def rollback(vault: Path, relative: str, state: Path, approval: str) -> dict:
    """Return this unchanged publication to private storage. Keep all backups."""
    with _safe():
        return _run(vault, relative, None, state, approval, True)
