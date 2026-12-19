"""Render optional legacy ranking pages from already computed statistics."""

from collections.abc import Sequence
from datetime import datetime

from .summary_pages import _metadata


def top_concepts_page(
    concepts: Sequence[tuple[str, float]], current_time: datetime
) -> str:
    """Format ranked concepts using the original UTC timestamp as the page ID."""
    items = [
        f"- [[{name}]] — Ranked #{rank} with PageRank score {score:.4f}"
        for rank, (name, score) in enumerate(concepts, 1)
    ]
    body = "\n".join(items) or "*No concepts found with PageRank scores.*"
    footer = _metadata(f"file_top_concepts_{current_time:%Y%m%d_%H%M%S}", 1)
    return f"## Top Concepts\n\n{body}\n\n{footer}\n"


def _mention_change(current: int, previous: int, growth: float) -> str:
    if previous == 0:
        return f"New concept with {current} mentions"
    if growth > 0 or growth < 0:
        direction = "up" if growth > 0 else "down"
        return f"Mentions {direction} {abs(growth * 100):.0f}% ({previous} → {current})"
    return f"Stable at {current} mentions"


def trending_topics_page(
    concepts: Sequence[tuple[str, int, int, float]],
    current_time: datetime,
    window_start: datetime,
) -> str:
    """Render the supplied window and counts without recomputing the ranking."""
    period = f"{window_start:%Y-%m-%d} to {current_time:%Y-%m-%d}"
    if concepts:
        items = (
            f"- [[{name}]] — {_mention_change(current, previous, growth)}"
            for name, current, previous, growth in concepts
        )
        body = f"*Analysis period: {period}*\n\n" + "\n".join(items)
    else:
        body = f"*No trending concepts found for the period from {period}.*"
    footer = _metadata(f"file_trending_topics_{current_time:%Y%m%d}", 1)
    return f"## Trending This Week\n\n{body}\n\n{footer}\n"
