"""Legacy Tier 2 and Tier 3 Markdown formats. No filesystem or provider access."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime


def generate_summary_id() -> str:
    """Allocate an identifier for a new legacy block."""
    return f"clm_{uuid.uuid4().hex[:8]}"


def _metadata(aclarai_id: str, version: int) -> str:
    return f"<!-- aclarai:id={aclarai_id} ver={version} -->\n^{aclarai_id}"


@dataclass
class SummaryBlock:
    """A legacy Tier 2 bullet list, links and matching block anchors."""

    summary_text: str
    aclarai_id: str
    version: int = 1
    source_block_ids: list[str] = field(default_factory=list)
    linked_concepts: list[str] = field(default_factory=list)
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if self.timestamp is None:
            self.timestamp = datetime.now(UTC)

    def to_markdown(self) -> str:
        lines = []
        for line in self.summary_text.strip().split("\n"):
            line = line.strip()
            if line:
                lines.append(line if line.startswith("- ") else f"- {line}")
        if lines:
            lines[-1] += f" ^{self.aclarai_id}"
        if self.linked_concepts:
            links = ", ".join(f"[[{concept}]]" for concept in self.linked_concepts)
            lines.extend(["", f"Related concepts: {links}"])
        lines.extend(["", _metadata(self.aclarai_id, self.version)])
        return "\n".join(lines)


@dataclass
class SummaryResult:
    """A legacy Tier 2 page and its generation status."""

    summary_blocks: list[SummaryBlock] = field(default_factory=list)
    source_file_context: str | None = None
    processing_time: float | None = None
    model_used: str | None = None
    error: str | None = None

    def to_markdown(self, title: str | None = None) -> str:
        sections = []
        if title:
            sections.extend([f"# {title}", ""])
        if self.source_file_context:
            sections.extend(
                [f"<!-- aclarai:source_context={self.source_file_context} -->", ""]
            )
        for index, block in enumerate(self.summary_blocks):
            if index:
                sections.append("")
            sections.append(block.to_markdown())
        return "\n".join(sections)

    @property
    def is_successful(self) -> bool:
        return self.error is None and bool(self.summary_blocks)


def _slug(name: str, fallback: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", name.lower().replace("/", "_"))
    return re.sub(r"[-\s]+", "_", slug).strip("_") or fallback


def concept_slug(concept_text: str) -> str:
    return _slug(concept_text, "unnamed_concept")


def subject_slug(subject_name: str) -> str:
    return _slug(subject_name, "untitled_subject")


def _file_stem(name: str, limit: int, fallback: str) -> str:
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    return re.sub(r"_+", "_", safe).strip("_")[:limit].rstrip("_") or fallback


def concept_filename(concept_text: str) -> str:
    return _file_stem(concept_text, 200, "unnamed_concept") + ".md"


def subject_filename(subject_name: str) -> str:
    return "Subject_" + _file_stem(subject_name, 180, "untitled_subject") + ".md"


def finish_concept_page(content: str, concept_id: str, version: int) -> str:
    """Preserve an existing footer in model output, or supply the missing one."""
    if f"<!-- aclarai:id={concept_id}" not in content:
        content += "\n\n" + _metadata(concept_id, version)
    return content


def concept_page(
    concept_text: str,
    concept_id: str,
    version: int,
    definition: str,
    examples: Iterable[tuple[str, str | None]] | None,
    related_concepts: Sequence[str] | None,
    *,
    empty_examples: str = "<!-- No examples available yet -->",
) -> str:
    """None suppresses the example placeholder or hides the See Also section."""
    lines = [f"## Concept: {concept_text}", "", definition, "", "### Examples"]
    if examples is not None:
        items = [
            f"- {text} ^{anchor}" if anchor is not None else f"- {text}"
            for text, anchor in examples
        ]
        lines.extend(items or [empty_examples])
    if related_concepts is not None:
        lines.extend(["", "### See Also"])
        if related_concepts:
            lines.extend(f"- [[{name}]]" for name in related_concepts)
        else:
            lines.append(
                "<!-- Related concepts will be added through concept linking -->"
            )
    lines.extend(["", _metadata(concept_id, version)])
    return "\n".join(lines)


def promoted_concept_page(concept_text: str, concept_id: str, version: int) -> str:
    """Render the initial promotion page before examples have been retrieved."""
    return concept_page(
        concept_text.strip(),
        concept_id,
        version,
        "This concept was automatically extracted and promoted from processed content.",
        (),
        (),
        empty_examples="<!-- Examples will be added when claims are linked to this concept -->",
    )


def subject_page(
    subject_name: str,
    summary_paragraph: str,
    concepts: Sequence[str],
    concept_blurbs: Mapping[str, str],
    common_threads_section: str,
) -> str:
    lines = [
        f"## Subject: {subject_name}",
        "",
        summary_paragraph,
        "",
        "### Included Concepts",
    ]
    for concept in concepts:
        blurb = concept_blurbs.get(concept, "A key component of this subject")
        lines.append(f"- [[{concept}]] — {blurb}")
    lines.extend(
        [
            "",
            "### Common Threads",
            common_threads_section,
            "",
            _metadata(f"subject_{subject_slug(subject_name)}", 1),
        ]
    )
    return "\n".join(lines)
