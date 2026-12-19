"""Golden outputs for legacy summary page callers using only Obsidian."""

from aclarai_obsidian import summary_pages as pages


def test_tier2_multiple_blocks_and_status():
    first = pages.SummaryBlock("  Fact\n\n- Another  ", "a", 0, ["src"], ["Map", "Key"])
    result = pages.SummaryResult([first, pages.SummaryBlock("Note", "b")], "Input")
    assert result.to_markdown("Example") == (
        "# Example\n\n<!-- aclarai:source_context=Input -->\n\n"
        "- Fact\n- Another ^a\n\nRelated concepts: [[Map]], [[Key]]\n\n"
        "<!-- aclarai:id=a ver=0 -->\n^a\n\n"
        "- Note ^b\n\n<!-- aclarai:id=b ver=1 -->\n^b"
    )
    assert first.timestamp.utcoffset().total_seconds() == 0
    assert result.is_successful
    assert not pages.SummaryResult().is_successful
    result.error = "incomplete"
    assert not result.is_successful


def test_promotion_and_completed_concept_share_the_same_page_format():
    name = " API/Latency  "
    assert pages.concept_filename(name) == "API_Latency.md"
    assert pages.concept_slug(name) == "api_latency"
    assert pages.promoted_concept_page(name, "x", 2) == (
        "## Concept: API/Latency\n\nThis concept was automatically extracted and "
        "promoted from processed content.\n\n### Examples\n"
        "<!-- Examples will be added when claims are linked to this concept -->\n\n"
        "### See Also\n<!-- Related concepts will be added through concept linking -->\n\n"
        "<!-- aclarai:id=x ver=2 -->\n^x"
    )
    page = pages.concept_page("API", "x", 0, "Description", [("Text", "a")], ["Map"])
    assert page == (
        "## Concept: API\n\nDescription\n\n### Examples\n- Text ^a\n\n"
        "### See Also\n- [[Map]]\n\n<!-- aclarai:id=x ver=0 -->\n^x"
    )
    assert pages.finish_concept_page(page, "x", 0) == page
    assert pages.finish_concept_page("Overview", "x", 0) == (
        "Overview\n\n<!-- aclarai:id=x ver=0 -->\n^x"
    )
    empty = pages.concept_page("API", "x", 1, "", (), None)
    assert "<!-- No examples available yet -->" in empty
    assert "See Also" not in empty
    withheld = pages.concept_page("API", "x", 1, "", None, None)
    assert "### Examples\n\n<!-- aclarai:id=x" in withheld


def test_names_links_and_metadata():
    assert pages.concept_filename("!?") == "unnamed_concept.md"
    assert pages.subject_filename("!?") == "Subject_untitled_subject.md"
    assert pages.subject_filename("Å" * 210) == "Subject_" + "Å" * 180 + ".md"
    assert pages.concept_filename("a" * 199 + " b") == "a" * 199 + ".md"
    assert pages.subject_slug(" a / b ") == "a___b"
    assert pages.subject_page(
        "A & B", "Overview", ["A", "B"], {"A": "Test"}, "- Theme"
    ) == (
        "## Subject: A & B\n\nOverview\n\n### Included Concepts\n"
        "- [[A]] — Test\n- [[B]] — A key component of this subject\n\n"
        "### Common Threads\n- Theme\n\n<!-- aclarai:id=subject_a_b ver=1 -->\n^subject_a_b"
    )
