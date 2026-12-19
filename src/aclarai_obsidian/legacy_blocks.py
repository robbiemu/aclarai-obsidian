"""Parse legacy vault markers without a watcher, graph driver or service config.

The entry points preserve distinct wire formats. Sync returns dictionaries
in source order and accepts unversioned IDs. Watch events carry character spans,
require a version and put the file block first. Tier 1 utterances keep speakers.
These parsers provide no publication authority.
"""

import re
from pathlib import Path
from typing import Any, NamedTuple

from . import digest


class aclaraiBlock(NamedTuple):
    """One watched block, with offsets measured in Unicode characters."""

    aclarai_id: str
    version: int
    content: str
    content_hash: str
    start_pos: int
    end_pos: int
    block_type: str


_SYNC_MARKER = re.compile(r"<!--\s*aclarai:id=([^-\s]+)(?:\s+ver=(\d+))?\s*-->")


def _preceding_line(content: str, position: int) -> str:
    return content[:position].rstrip().rsplit("\n", 1)[-1].strip()


def _event(block: aclaraiBlock) -> dict[str, Any]:
    return {
        "aclarai_id": block.aclarai_id,
        "version": block.version,
        "content_hash": block.content_hash,
        "block_type": block.block_type,
    }


class BlockParser:
    """Compatibility parser for both scheduled sync and reactive watching."""

    INLINE_BLOCK_PATTERN = re.compile(
        r"<!--\s*aclarai:id=([^\s]+)\s+ver=(\d+)\s*-->", re.IGNORECASE
    )
    FILE_BLOCK_PATTERN = re.compile(
        INLINE_BLOCK_PATTERN.pattern + r"\s*$", re.IGNORECASE | re.MULTILINE
    )

    def calculate_content_hash(self, semantic_text: str) -> str:
        """Legacy block identity ignores differences in whitespace."""
        return digest(" ".join(semantic_text.split()))

    def _compute_content_hash(self, content: str) -> str:
        return self.calculate_content_hash(content)

    def extract_semantic_text_for_block(
        self, content: str, id_match: re.Match[str]
    ) -> str:
        # Sync historically treats a short trailing anchor as part of the footer.
        if len(content[id_match.start() :].strip()) <= len(id_match[0]) + 10:
            return content[: id_match.start()].strip()
        return _preceding_line(content, id_match.start())

    def extract_aclarai_blocks(self, content: str) -> list[dict[str, Any]]:
        blocks = []
        for match in _SYNC_MARKER.finditer(content):
            text = self.extract_semantic_text_for_block(content, match)
            if text:
                blocks.append(
                    {
                        "aclarai_id": match[1],
                        "version": int(match[2] or 1),
                        "semantic_text": text,
                        "content_hash": self.calculate_content_hash(text),
                        "comment_position": match.start(),
                    }
                )
        return blocks

    def find_block_by_id(self, content: str, aclarai_id: str) -> dict[str, Any] | None:
        return next(
            (
                b
                for b in self.extract_aclarai_blocks(content)
                if b["aclarai_id"] == aclarai_id
            ),
            None,
        )

    def parse_file(self, file_path: Path) -> list[aclaraiBlock]:
        try:
            return self.parse_content(file_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise FileNotFoundError(f"File not found: {file_path}") from None
        except OSError as exc:
            raise OSError(f"Error reading file {file_path}: {exc}") from exc

    def parse_content(self, content: str) -> list[aclaraiBlock]:
        file_block = self._extract_file_block(content)
        blocks = [file_block] if file_block else []
        blocks.extend(self._extract_inline_blocks(content))
        return blocks

    def _extract_file_block(self, content: str) -> aclaraiBlock | None:
        # The original watcher checks up to four trailing lines for a footer.
        lines = content.split("\n")
        for index in range(len(lines) - 1, max(-1, len(lines) - 5), -1):
            line = lines[index].strip()
            if not line:
                continue
            match = self.INLINE_BLOCK_PATTERN.match(line)
            if match:
                text = "\n".join(lines[:index]).rstrip()
                return aclaraiBlock(
                    match[1],
                    int(match[2]),
                    text,
                    self._compute_content_hash(text),
                    0,
                    len(text),
                    "file",
                )
            break
        return None

    def _extract_inline_blocks(self, content: str) -> list[aclaraiBlock]:
        blocks = []
        for match in self.INLINE_BLOCK_PATTERN.finditer(content):
            start = content.rfind("\n", 0, match.start()) + 1
            if (
                not content[match.end() :].strip()
                and not content[start : match.start()].strip()
            ):
                continue
            part = self._extract_block_content(content, match)
            if part:
                text = part["content"]
                blocks.append(
                    aclaraiBlock(
                        match[1],
                        int(match[2]),
                        text,
                        self._compute_content_hash(text),
                        part["start_pos"],
                        match.end(),
                        "inline",
                    )
                )
        return blocks

    def _extract_block_content(
        self, content: str, comment_match: re.Match[str]
    ) -> dict[str, Any] | None:
        text = _preceding_line(content, comment_match.start())
        if not text:
            return None
        return {
            "content": text,
            "start_pos": content.rfind(text, 0, comment_match.start()),
        }

    def compare_blocks(
        self, old_blocks: list[aclaraiBlock], new_blocks: list[aclaraiBlock]
    ) -> dict[str, list[dict[str, Any]]]:
        old = {block.aclarai_id: block for block in old_blocks}
        new = {block.aclarai_id: block for block in new_blocks}
        modified = []
        for key, block in new.items():
            before = old.get(key)
            if before and (
                before.content_hash != block.content_hash
                or before.version != block.version
            ):
                modified.append(
                    {
                        "aclarai_id": key,
                        "old_version": before.version,
                        "new_version": block.version,
                        "old_hash": before.content_hash,
                        "new_hash": block.content_hash,
                        "block_type": block.block_type,
                    }
                )
        return {
            "added": [_event(block) for key, block in new.items() if key not in old],
            "modified": modified,
            "deleted": [_event(block) for key, block in old.items() if key not in new],
        }


def concept_name(content: str) -> str | None:
    """Read the cluster lookup name from a legacy concept's metadata."""
    marker = re.search(r"aclarai:id=concept_([^\s]+)", content)
    return marker[1] if marker else None


def concept_semantic_text(file_content: str) -> str:
    """For concept embeddings, strip metadata lines and keep internal whitespace."""
    return "\n".join(
        line
        for line in file_content.splitlines()
        if not line.strip().startswith(("<!-- aclarai:", "^"))
    ).strip()


def find_summary(directory: Path, aclarai_id: str) -> Path | None:
    """Find a legacy summary by exact marker within the configured Tier 2 tree."""
    marker = re.compile(rf"aclarai:id={re.escape(aclarai_id)}(?=\s|-->|$)")
    for path in directory.rglob("*.md"):
        try:
            if (
                path.is_file()
                and not path.is_symlink()
                and marker.search(path.read_text(encoding="utf-8"))
            ):
                return path
        except (OSError, UnicodeError):
            continue
    return None


def parse_tier1_utterances(tier1_content: str) -> list[dict[str, str]]:
    """Recover speaker-prefixed, possibly multiline utterances for chunking.

    This format requires versioned markers on their own lines. The final
    utterance can end at its marker without a trailing block anchor.
    """
    blocks = []
    identity = speaker = text = ""
    marker = re.compile(r"<!-- aclarai:id=([a-z0-9_]+) ver=\d+ -->")
    prefix = re.compile(r"^([^:<]+):\s*(.+)$")

    def finish() -> None:
        if identity and text:
            blocks.append(
                {
                    "aclarai_id": identity,
                    "speaker": speaker or "Unknown",
                    "text": text.strip(),
                }
            )

    for raw in tier1_content.split("\n"):
        line = raw.strip()
        if not line or line.startswith(
            ("<!-- aclarai:title=", "<!-- aclarai:created_at=")
        ):
            continue
        if match := marker.match(line):
            identity = match[1]
        elif match := prefix.match(line):
            finish()
            speaker, text = match[1].strip(), match[2].strip()
        elif line.startswith("^") and identity:
            finish()
            identity = speaker = text = ""
        elif speaker:
            text += " " + line
    finish()
    return blocks
