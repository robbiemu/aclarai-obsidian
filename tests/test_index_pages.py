from datetime import UTC, datetime

from aclarai_obsidian.index_pages import top_concepts_page, trending_topics_page

NOW = datetime(2024, 1, 15, 9, 30, 12, tzinfo=UTC)
START = datetime(2024, 1, 8, 9, 30, 12, tzinfo=UTC)


def test_ranking_links_and_timestamp():
    footer = (
        "<!-- aclarai:id=file_top_concepts_20240115_093012 ver=1 -->\n"
        "^file_top_concepts_20240115_093012\n"
    )
    assert top_concepts_page([("A", 0.75), ("B", 0.04679)], NOW) == (
        "## Top Concepts\n\n"
        "- [[A]] — Ranked #1 with PageRank score 0.7500\n"
        "- [[B]] — Ranked #2 with PageRank score 0.0468\n\n" + footer
    )
    assert top_concepts_page([], NOW) == (
        "## Top Concepts\n\n*No concepts found with PageRank scores.*\n\n" + footer
    )


def test_trends_keep_analysis_window_and_mention_deltas():
    footer = "<!-- aclarai:id=file_trending_topics_20240115 ver=1 -->\n^file_trending_topics_20240115\n"
    concepts = [
        ("First", 4, 0, 1000.0),
        ("Up", 5, 4, 0.25),
        ("Down", 3, 4, -0.25),
        ("Same", 4, 4, 0.0),
    ]
    assert trending_topics_page(concepts, NOW, START) == (
        "## Trending This Week\n\n*Analysis period: 2024-01-08 to 2024-01-15*\n\n"
        "- [[First]] — New concept with 4 mentions\n"
        "- [[Up]] — Mentions up 25% (4 → 5)\n"
        "- [[Down]] — Mentions down 25% (4 → 3)\n"
        "- [[Same]] — Stable at 4 mentions\n\n" + footer
    )
    assert trending_topics_page([], NOW, START) == (
        "## Trending This Week\n\n"
        "*No trending concepts found for the period from 2024-01-08 to 2024-01-15.*\n\n"
        + footer
    )
