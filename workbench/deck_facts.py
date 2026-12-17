"""Deck-level fact boundary read back from the confirmed outline.

``project_writer.create_outline`` writes the user-confirmed deck thesis into
``outline.md`` under ``## 核心观点``. A per-page brief can be compressed without its
status qualifier, so the deck-level statement is the remaining carrier of what is
already done versus still planned or undecided. This module only reads that existing
section back; it adds no new state and never invents content.
"""

from __future__ import annotations

from pathlib import Path

DECK_THESIS_HEADING = "## 核心观点"
DECK_THESIS_MAX_CHARS = 600
BASE_PRECEDENCE_LINE = (
    "- Follow the original slide brief first, then the project design spec, blueprint, art direction,"
    " reference pack, and slide task."
)
BOUNDED_PRECEDENCE_LINE = (
    "- Follow the original slide brief first, then the deck fact boundary when present, then the project"
    " design spec, blueprint, art direction, reference pack, and slide task."
)
NORMAL_RESTRICTION_LINE = (
    "\n- The deck fact boundary only restricts status strength: an item the deck states as planned or"
    " undecided must not be raised to already carried out. It licenses no business content that the"
    " original slide brief lacks."
)
STRUCTURED_GUARDRAIL_LINE = (
    "- The deck fact boundary below only restricts status strength: an item the deck states as planned or"
    " undecided must not be raised to already carried out, and it licenses no new content."
)
ABSENT_PARTS = {
    "block": "",
    "section": "",
    "precedence_line": BASE_PRECEDENCE_LINE,
    "restriction_line": "",
    "guardrail_line": "",
}


def read_deck_thesis(outline_text: str) -> str:
    """Return the confirmed deck thesis, or "" when it cannot be carried whole.

    An over-long thesis is dropped instead of truncated: a cut-off sentence would
    turn the fact boundary itself into a statement missing its qualifier.
    """
    if not outline_text:
        return ""
    collected: list[str] = []
    inside_section = False
    for line in outline_text.splitlines():
        stripped = line.strip()
        if not inside_section:
            if stripped == DECK_THESIS_HEADING or stripped.startswith(f"{DECK_THESIS_HEADING} "):
                inside_section = True
            continue
        if stripped.startswith("#"):
            break
        if stripped:
            collected.append(stripped)
    thesis = "".join(collected).strip()
    if not thesis or len(thesis) > DECK_THESIS_MAX_CHARS:
        return ""
    return thesis


def deck_fact_boundary_block(project_path: Path) -> str:
    """Render the deck fact boundary section, or "" when no thesis was confirmed."""
    outline_path = project_path / "outline.md"
    if not outline_path.exists():
        return ""
    thesis = read_deck_thesis(outline_path.read_text(encoding="utf-8", errors="replace"))
    if not thesis:
        return ""
    return (
        "## deck fact boundary\n"
        "- Restriction only: an item this deck states as planned or undecided must not be "
        "shown as already carried out. It authorizes no new business content and is not "
        "on-canvas copy.\n"
        f"- {thesis}"
    )


def deck_fact_prompt_parts(project_path: Path) -> dict[str, str]:
    """Return every deck-boundary prompt fragment, or base wording when none applies.

    A deck without a confirmed thesis must keep byte-identical prompts: instructions about a
    section that never arrives would dangle in every single-page and explicit per-page request.
    """
    block = deck_fact_boundary_block(project_path)
    if not block:
        return {
            "block": "",
            "section": "",
            "precedence_line": BASE_PRECEDENCE_LINE,
            "restriction_line": "",
            "guardrail_line": "",
        }
    return {
        "block": block,
        "section": f"{block}\n\n",
        "precedence_line": BOUNDED_PRECEDENCE_LINE,
        "restriction_line": NORMAL_RESTRICTION_LINE,
        "guardrail_line": STRUCTURED_GUARDRAIL_LINE,
    }
