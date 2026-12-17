from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .state import backup_slide_revision


def normalize_polish_effort(value: Any) -> str:
    if value in (None, ""):
        return "balanced"
    if value not in ("fast", "balanced"):
        raise ValueError("polish_effort must be 'fast' or 'balanced'.")
    return value


def run_progressive_slide_generation(
    *,
    project_name: str,
    project_path: Path,
    status: dict,
    slide: dict,
    config: Any,
    target: Path,
    generate: Callable[[str, Any], str],
    polish_effort: str,
    max_blocks: int,
    plan_slide_blocks: Callable[..., list[dict[str, str]]],
    build_slide_prompt: Callable[..., str],
    extract_svg: Callable[[str], str],
    write_svg: Callable[[Path, str], None],
    set_progress_state: Callable[..., None],
    persist_current_slide: Callable[..., tuple[dict, dict]],
    clear_progress_state: Callable[[dict], None],
    on_polish_start: Callable[[], None],
) -> tuple[str, list[dict[str, str]]]:
    blocks = plan_slide_blocks(project_path, slide, max_blocks=max_blocks)
    block_total = len(blocks)
    set_progress_state(slide, phase="scaffold", block_total=block_total, block_completed=0, current_block_label="scaffold")
    status, slide = persist_current_slide(project_path, status, slide)
    scaffold_svg = extract_svg(
        generate(
            build_slide_prompt(project_name, project_path, slide, phase="scaffold", block_payload=None, prior_svg=""),
            config,
        )
    )
    write_svg(target, scaffold_svg)
    slide["has_svg"] = True
    slide["svg_path"] = f"svg_output/slide_{int(slide.get('slide_no') or slide.get('slide_id') or 0):02d}.svg"
    status, slide = persist_current_slide(project_path, status, slide)
    current_svg = scaffold_svg
    for index, block in enumerate(blocks, start=1):
        label = block.get("label") or f"block_{index}"
        set_progress_state(
            slide,
            phase=f"block_{index}",
            block_total=block_total,
            block_completed=index - 1,
            current_block_label=label,
        )
        status, slide = persist_current_slide(project_path, status, slide)
        block_svg = extract_svg(
            generate(
                build_slide_prompt(
                    project_name,
                    project_path,
                    slide,
                    phase=f"block_{index}",
                    block_payload=block,
                    prior_svg=current_svg,
                ),
                config,
            )
        )
        write_svg(target, block_svg)
        current_svg = block_svg
        set_progress_state(
            slide,
            phase=f"block_{index}",
            block_total=block_total,
            block_completed=index,
            current_block_label=label,
        )
        slide["has_svg"] = True
        status, slide = persist_current_slide(project_path, status, slide)

    if polish_effort == "balanced":
        on_polish_start()
        backup_slide_revision(project_path, int(slide.get("slide_no") or slide.get("slide_id") or 0), "before-polish")
        set_progress_state(
            slide,
            phase="polish",
            block_total=block_total,
            block_completed=block_total,
            current_block_label="polish",
        )
        status, slide = persist_current_slide(project_path, status, slide)
        current_svg = extract_svg(
            generate(
                build_slide_prompt(project_name, project_path, slide, phase="polish", block_payload=None, prior_svg=current_svg),
                config,
            )
        )
        write_svg(target, current_svg)

    clear_progress_state(slide)
    persist_current_slide(project_path, status, slide)
    return current_svg, blocks


def run_single_pass_slide_generation(
    *,
    project_name: str,
    project_path: Path,
    status: dict,
    slide: dict,
    config: Any,
    target: Path,
    generate: Callable[[str, Any], str],
    polish_effort: str,
    build_slide_prompt: Callable[..., str],
    extract_svg: Callable[[str], str],
    write_svg: Callable[[Path, str], None],
    set_progress_state: Callable[..., None],
    persist_current_slide: Callable[..., tuple[dict, dict]],
    clear_progress_state: Callable[[dict], None],
    on_polish_start: Callable[[], None],
) -> tuple[str, list[dict[str, str]]]:
    svg = extract_svg(generate(build_slide_prompt(project_name, project_path, slide, phase="full"), config))
    if polish_effort == "fast":
        return svg, []

    on_polish_start()
    write_svg(target, svg)
    slide_no = int(slide.get("slide_no") or slide.get("slide_id") or 0)
    slide["has_svg"] = True
    slide["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"
    backup_slide_revision(project_path, slide_no, "before-polish")
    set_progress_state(slide, phase="polish", block_total=0, block_completed=0, current_block_label="polish")
    status, slide = persist_current_slide(project_path, status, slide)
    svg = extract_svg(
        generate(build_slide_prompt(project_name, project_path, slide, phase="polish", prior_svg=svg), config)
    )
    write_svg(target, svg)
    clear_progress_state(slide)
    persist_current_slide(project_path, status, slide)
    return svg, []
