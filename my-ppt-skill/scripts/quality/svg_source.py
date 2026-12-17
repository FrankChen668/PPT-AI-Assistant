"""One answer to "which directory's SVG files define this deck".

The delivered slide order is whatever the exporter reads, and QA has to check the same directory or it
measures a different deck than the one that shipped. ``build_project.py`` exports from ``svg_final``
(``scripts/build_project.py:1352-1355``) after ``finalize_project`` has copied the authored
``svg_output`` into it, and the export entry point defaults to ``"final"`` before falling back to
``"output"`` (``scripts/svg_to_pptx.py:79``,
``ppt-ai-core/scripts/svg_to_pptx/pptx_discovery.py:25-36``), so ``svg_final`` defines the deck whenever
it holds the authored pages and ``svg_output`` is the pre-finalize answer.
"""

from __future__ import annotations

from pathlib import Path

SVG_DIR_CANDIDATES = ("svg_final", "svg_output")


def choose_svg_dir(project_dir: Path, requested: str | None) -> Path:
    """Return the directory whose ``slide_NN.svg`` files the exporter will read."""
    if requested:
        return project_dir / requested
    for name in SVG_DIR_CANDIDATES:
        candidate = project_dir / name
        if candidate.exists() and any(candidate.glob("slide_*.svg")):
            return candidate
    return project_dir / "svg_output"
