from __future__ import annotations

import json
import re
import shutil
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from workbench.formal_planning import _skill_function, apply_formal_planning_status, run_formal_planning
from workbench.page_director import direct_page
from workbench.prompt_intake import compact_for_blueprint, normalize_prompt_intake, normalize_submission_prompt
from workbench.state import add_event, load_status, save_status


PAGE_TYPES = {"content", "cover", "toc", "section"}
CONTENT_HANDLING_OPTIONS = {"preserve", "polish", "expand"}
PAGE_STYLE_OPTIONS = {"business_simple", "software_consulting"}
DEFAULT_CONTENT_HANDLING = "polish"
DEFAULT_PAGE_STYLE = "business_simple"
DEFAULT_LAYOUT_TAG = "Statement-Bold"
DEFAULT_VISUAL_BRIEF = "等待用户补充本页提示词。"
DEFAULT_SCENE_TYPE = "codex_companion"
BLUEPRINT_BODY_CHAR_LIMIT = 340
BLUEPRINT_SUPPORT_CHAR_LIMIT = 140


def require_page_type(value: str) -> str:
    page_type = str(value or "content").strip()
    if page_type not in PAGE_TYPES:
        raise ValueError("page_type must be one of: content, cover, section, toc.")
    return page_type


def normalize_content_handling(value: object) -> str:
    content_handling = str(value or DEFAULT_CONTENT_HANDLING).strip()
    return content_handling if content_handling in CONTENT_HANDLING_OPTIONS else DEFAULT_CONTENT_HANDLING


def normalize_page_style(value: object) -> str:
    page_style = str(value or DEFAULT_PAGE_STYLE).strip()
    return page_style if page_style in PAGE_STYLE_OPTIONS else DEFAULT_PAGE_STYLE


def read_json(path: Path, fallback: Any = None) -> Any:
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def is_true_single_page_workflow(status: dict | None) -> bool:
    if not isinstance(status, dict):
        return False
    deck_type = str(status.get("deck_type") or "").strip()
    workflow_mode = str(status.get("workflow_mode") or "single_page").strip()
    return deck_type == "single" and workflow_mode == "single_page"


def read_blueprint(target: Path) -> dict:
    blueprint = read_json(target / "blueprint.json", {})
    if not isinstance(blueprint, dict):
        raise ValueError("blueprint.json must contain an object.")
    return blueprint


def default_page_title(slide_id: int) -> str:
    return f"第 {slide_id} 页"


def infer_title_from_prompt(prompt: str) -> str:
    match = re.search(r"《([^》\n]{1,80})》", str(prompt or ""))
    if match:
        return match.group(1).strip()
    for line in str(prompt or "").splitlines():
        clean = line.strip()
        if clean.startswith("主标题："):
            return clean.removeprefix("主标题：").strip()[:80]
    return ""


def normalize_page_title(slide_id: int, title: str, prompt: str) -> str:
    clean_title = str(title or "").strip()
    inferred = infer_title_from_prompt(prompt)
    title_looks_like_prompt = len(clean_title) > 80 or "\n" in clean_title or "【" in clean_title
    if inferred and (not clean_title or clean_title == default_page_title(slide_id) or title_looks_like_prompt):
        return inferred
    return clean_title or inferred or default_page_title(slide_id)


def compact_page_body(text: str, limit: int = 700) -> str:
    clean = str(text or "").strip()
    if len(clean) <= limit:
        return clean
    section_patterns = [
        r"【上屏内容】(?P<body>.*?)(?:【推荐版式】|【视觉要求】|【底部结论】|【生成注意】|$)",
        r"【页面定位】(?P<body>.*?)(?:【上屏内容】|【推荐版式】|【视觉要求】|【底部结论】|【生成注意】|$)",
    ]
    chunks: list[str] = []
    for pattern in section_patterns:
        match = re.search(pattern, clean, re.S)
        if match:
            chunks.append(match.group("body").strip())
    if chunks:
        clean = "\n\n".join(chunks)
    lines = []
    for raw_line in clean.splitlines():
        line = raw_line.strip()
        if not line or (line.startswith("【") and line.endswith("】")):
            continue
        lines.append(line)
    compact = "\n".join(lines)
    return compact[:limit].rstrip()


def build_blueprint_content_fields(title: str, prompt: str, *, eyebrow: str | None = None) -> dict[str, str]:
    intake = normalize_prompt_intake(str(title or ""), str(prompt or ""))
    compact = compact_for_blueprint(
        intake,
        body_limit=BLUEPRINT_BODY_CHAR_LIMIT,
        support_limit=BLUEPRINT_SUPPORT_CHAR_LIMIT,
    )
    content: dict[str, str] = {
        "headline": str(compact.get("headline") or title or "").strip(),
        "body": str(compact.get("body") or "").strip(),
        "statement": str(compact.get("statement") or title or "").strip(),
        "support": str(compact.get("support") or "").strip(),
    }
    if eyebrow is not None:
        content["eyebrow"] = eyebrow
    return content


def merge_iteration_note(prompt: object, iteration_note: object) -> str:
    base = str(prompt or "").strip()
    note = str(iteration_note or "").strip()
    if not note:
        return base
    if not base:
        return f"追加修改要求：\n{note}"
    return f"{base}\n\n追加修改要求：\n{note}"


def must_keep_claims_from_content(content_fields: dict[str, str]) -> list[str]:
    claims: list[str] = []
    for key in ("statement", "headline"):
        value = re.sub(r"\s+", " ", str(content_fields.get(key) or "")).strip()
        if not value:
            continue
        if len(value) > 90:
            value = value[:90].rstrip()
        if value not in claims:
            claims.append(value)
    return claims


def build_page_visual_contract(slide_id: int, title: str, prompt: str) -> dict:
    clean_title = normalize_page_title(slide_id, title, prompt)
    compact_prompt = compact_page_body(prompt, 420) or DEFAULT_VISUAL_BRIEF
    return {
        "scene_type": DEFAULT_SCENE_TYPE,
        "generation_strategy": "api_auto",
        "focal_point": "top decision-zone headline",
        "primary_read_path": ["headline", "key blocks", "takeaway"],
        "composition_grammar": "one strong headline with concise structured support and restrained accent color",
        "hierarchy_ladder": "headline 42-56, body 16-24, note 13-18",
        "density_budget": {"max_text_nodes": 28, "max_body_lines": 10, "max_chars": 700},
        "whitespace_target": "open business canvas with clear safe margins",
        "template_inheritance": "free design; no fixed template selected",
        "anti_patterns": ["decorative clutter", "dense table", "prompt text on canvas"],
        "critic_checks": ["headline visible", "no overflow", "no unsupported SVG nodes"],
        "layout_intent": "support progressive page authoring",
        "bbox_budget": {
            "headline": {"x": 96, "y": 80, "w": 1088, "h": 150},
            "body": {"x": 96, "y": 240, "w": 1088, "h": 360},
        },
        "text_budget": {"headline": clean_title[:80], "body": compact_prompt},
        "text_capacity_safety_margin": 0.12,
        "deterministic_scaffold": {"allowed": False, "purpose": "AI authors SVG per page"},
        "must_avoid": ["foreignObject", "render_svg.py", "out-of-blueprint slides"],
        "pre_authoring_checks": ["read design_spec.md", "read blueprint.json", "read slide_visual_plan.json"],
    }


def build_initial_status_from_blueprint(name: str, target: Path) -> dict:
    slides = []
    try:
        blueprint = read_blueprint(target)
        raw_slides = blueprint.get("slides") if isinstance(blueprint, dict) else []
        if isinstance(raw_slides, list):
            for index, slide in enumerate(raw_slides, start=1):
                content = slide.get("content", {}) if isinstance(slide, dict) else {}
                title = ""
                if isinstance(slide, dict):
                    title = str(slide.get("title") or content.get("headline") or content.get("statement") or "").strip()
                slides.append(
                    {
                        "slide_id": int(slide.get("id") or index) if isinstance(slide, dict) else index,
                        "slide_no": index,
                        "title": title or f"{index}. 未命名页面",
                        "page_type": str(slide.get("page_type") or "content") if isinstance(slide, dict) else "content",
                        "prompt": str(content.get("body") or content.get("support") or "") if isinstance(content, dict) else "",
                        "status": "waiting_codex",
                        "svg_path": f"svg_output/slide_{index:02d}.svg",
                        "has_svg": False,
                        "qa_status": "not_run",
                        "revision_count": 0,
                        "last_error": "",
                    }
                )
    except Exception:
        slides = []
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "schema_version": 2,
        "project": name,
        "route_id": "",
        "route_label": "",
        "route_policy": {"allowed_actions": [], "forbidden_actions": []},
        "route_template_mode": "free",
        "route_template_required": False,
        "workflow_mode": "prompt_deck",
        "workflow_label": "一句话生成 PPT",
        "recommended_next_action": {
            "key": "auto_generate",
            "label": "自动生成页面",
            "detail": "项目文件已存在，可继续生成缺失页面。",
        },
        "deck_type": "multi",
        "slide_count": len(slides),
        "style_profile": "",
        "template_mode": "free",
        "template_bound": False,
        "template_binding_note": "No concrete template is bound yet.",
        "template_id": "",
        "project_status": "project_created",
        "created_at": now,
        "updated_at": now,
        "slides": slides,
        "export": {
            "status": "not_ready",
            "ready": False,
            "pptx_path": "",
            "last_returncode": None,
            "last_error": "",
        },
        "events": [],
    }


def build_page_slide(
    slide_id: int,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    slide_no: int | None = None,
) -> dict:
    page_number = int(slide_no or slide_id)
    clean_title = normalize_page_title(page_number, title, prompt)
    clean_prompt = prompt.strip()
    return {
        "id": slide_id,
        "slide_no": page_number,
        "title": clean_title,
        "layout_tag": DEFAULT_LAYOUT_TAG,
        "page_type": page_type,
        "content_handling": normalize_content_handling(content_handling),
        "page_style": normalize_page_style(page_style),
        "narrative_intent": "Present this page clearly as part of a progressively authored deck.",
        "content_density": "medium",
        "content": build_blueprint_content_fields(clean_title, clean_prompt),
    }


def build_page_visual_plan(
    slide_id: int,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    mode: str = "append_page",
    slide_no: int | None = None,
    text_capacity_safety_margin: float = 0.12,
) -> dict:
    page_number = int(slide_no or slide_id)
    clean_title = normalize_page_title(page_number, title, prompt)
    compact_prompt = compact_page_body(prompt, 420) or DEFAULT_VISUAL_BRIEF
    director = direct_page(title=clean_title, prompt=prompt, mode=mode, page_type_hint=page_type)
    content_fields = build_blueprint_content_fields(clean_title, prompt)
    visual_contract = build_page_visual_contract(slide_id, clean_title, prompt)
    visual_contract["text_capacity_safety_margin"] = text_capacity_safety_margin
    visual_contract.update(director["visual_contract_patch"])
    evaluate_text_box_capacity = _skill_function("copyfit_contract", "evaluate_text_box_capacity")
    text_capacity = {
        "safety_margin": text_capacity_safety_margin,
        "boxes": {
            "headline": evaluate_text_box_capacity(
                clean_title,
                box_width_px=1088,
                font_size_px=48,
                max_lines=2,
                safety_margin=text_capacity_safety_margin,
            ),
            "body": evaluate_text_box_capacity(
                content_fields["body"],
                box_width_px=1088,
                font_size_px=22,
                max_lines=10,
                safety_margin=text_capacity_safety_margin,
            ),
        },
    }
    density_budget = visual_contract.get("density_budget")
    if not isinstance(density_budget, dict):
        density_budget = {"max_text_nodes": 28, "max_body_lines": 10, "max_chars": 700}
    return {
        "slide_id": slide_id,
        "slide_no": page_number,
        "title": clean_title,
        "page_type": page_type,
        "content_handling": normalize_content_handling(content_handling),
        "page_style": normalize_page_style(page_style),
        "layout_tag": DEFAULT_LAYOUT_TAG,
        "narrative_intent": "Present this page clearly as part of a progressively authored deck.",
        "page_type_decision": director["page_type_decision"],
        "circle_role": director["circle_role"],
        "selected_archetype": director["selected_archetype"],
        "visual_archetype": director["visual_archetype"],
        "composition_intent": director["composition_intent"],
        "hierarchy_strategy": director["hierarchy_strategy"],
        "layout_objective": director["composition_intent"],
        "density_budget": density_budget,
        "dominance_map": {
            "primary": "headline",
            "secondary": "main visual structure",
            "tertiary": "takeaway or supporting note",
        },
        "must_keep_claims": must_keep_claims_from_content(content_fields),
        "rhythm_role": director["rhythm_role"],
        "argument_pattern": director["argument_pattern"],
        "golden_reference": director["golden_reference"],
        "text_capacity": text_capacity,
        "proof_objects": director["proof_objects"],
        "reference_slides": [],
        "variation_rule": director["variation_rule"],
        "visual_brief": compact_prompt,
        "avoid": [
            "Do not use foreignObject.",
            "Do not run render_svg.py.",
            "Do not include prompt instructions on the slide canvas.",
        ],
        "scene_route": {"scene_type": DEFAULT_SCENE_TYPE, "generation_strategy": "api_auto"},
        "execution": {"strategy": "api_auto"},
        "execution_policy": {
            "scene_type": DEFAULT_SCENE_TYPE,
            "generation_strategy": "api_auto",
            "risk_level": "medium",
            "required_loop": "structure_pass -> polish_pass -> critic_gate",
            "qa_strictness": "standard",
            "expected_first_pass_rules": [
                "viewBox is 0 0 1280 720",
                "native SVG text only",
                "no overlapping text",
            ],
        },
        "visual_contract": visual_contract,
        "page_prompt_pattern": director["page_prompt_pattern"],
    }


def build_page_status(
    slide_id: int,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    slide_no: int | None = None,
) -> dict:
    page_number = int(slide_no or slide_id)
    clean_title = normalize_page_title(page_number, title, prompt)
    return {
        "slide_id": slide_id,
        "slide_no": page_number,
        "title": clean_title,
        "page_type": page_type,
        "content_handling": normalize_content_handling(content_handling),
        "page_style": normalize_page_style(page_style),
        "prompt": prompt,
        "status": "waiting_codex",
        "svg_path": f"svg_output/slide_{page_number:02d}.svg",
        "has_svg": False,
        "qa_status": "not_run",
        "revision_count": 0,
        "last_error": "",
    }


def remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def archive_deleted_slide_artifacts(target: Path, slide_id: int) -> str:
    stem = f"slide_{slide_id:02d}"
    archive_dir = target / ".workbench_archive" / "deleted-slides" / f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{stem}"
    artifact_specs = [
        ("svg_output", ".svg"),
        ("svg_final", ".svg"),
        ("agent_tasks", ".md"),
        ("agent_tasks", ".json"),
        ("executor_packets", ".json"),
        ("executor_packets", ".md"),
        ("exports/single-pages", ".pptx"),
    ]
    archived_any = False
    for folder, suffix in artifact_specs:
        src = target / folder / f"{stem}{suffix}"
        if not src.exists():
            continue
        dst = archive_dir / folder / f"{stem}{suffix}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)
        archived_any = True
    single_pages_dir = target / "exports" / "single-pages"
    for src in sorted(single_pages_dir.glob(f"{stem}--*.pptx")):
        dst = archive_dir / "exports" / "single-pages" / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)
        archived_any = True
    work_dir = target / "exports" / "single-pages" / "_work" / stem
    if work_dir.exists():
        dst = archive_dir / "exports" / "single-pages" / "_work" / stem
        dst.parent.mkdir(parents=True, exist_ok=True)
        work_dir.replace(dst)
        archived_any = True
    revision_dir = target / "revisions" / stem
    if revision_dir.exists():
        dst = archive_dir / "revisions" / stem
        dst.parent.mkdir(parents=True, exist_ok=True)
        revision_dir.replace(dst)
        archived_any = True
    return str(archive_dir.relative_to(target)).replace("\\", "/") if archived_any else ""


def move_path(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    remove_path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.replace(dst)


def rename_slide_artifacts(target: Path, old_id: int, new_id: int) -> None:
    if old_id == new_id:
        return
    old_stem = f"slide_{old_id:02d}"
    new_stem = f"slide_{new_id:02d}"
    artifact_specs = [
        ("svg_output", ".svg"),
        ("svg_final", ".svg"),
        ("agent_tasks", ".md"),
        ("agent_tasks", ".json"),
        ("executor_packets", ".json"),
        ("executor_packets", ".md"),
        ("exports/single-pages", ".pptx"),
    ]
    for folder, suffix in artifact_specs:
        move_path(target / folder / f"{old_stem}{suffix}", target / folder / f"{new_stem}{suffix}")
    single_pages_dir = target / "exports" / "single-pages"
    for src in sorted(single_pages_dir.glob(f"{old_stem}--*.pptx")):
        suffix = src.name[len(old_stem) :]
        move_path(src, single_pages_dir / f"{new_stem}{suffix}")
    move_path(target / "revisions" / old_stem, target / "revisions" / new_stem)
    move_path(target / "exports" / "single-pages" / "_work" / old_stem, target / "exports" / "single-pages" / "_work" / new_stem)


def delete_slide_artifacts(target: Path, slide_id: int) -> None:
    stem = f"slide_{slide_id:02d}"
    artifact_specs = [
        ("svg_output", ".svg"),
        ("svg_final", ".svg"),
        ("agent_tasks", ".md"),
        ("agent_tasks", ".json"),
        ("executor_packets", ".json"),
        ("executor_packets", ".md"),
        ("exports/single-pages", ".pptx"),
    ]
    for folder, suffix in artifact_specs:
        remove_path(target / folder / f"{stem}{suffix}")
    for path in (target / "exports" / "single-pages").glob(f"{stem}--*.pptx"):
        remove_path(path)
    remove_path(target / "revisions" / stem)
    remove_path(target / "exports" / "single-pages" / "_work" / stem)


def default_title_after_reindex(title: str, old_id: int, new_id: int) -> str:
    clean = str(title or "").strip()
    return default_page_title(new_id) if clean == default_page_title(old_id) else clean


def reindex_blueprint_slides(slides: list, deleted_slide_id: int) -> list:
    next_slides: list[dict[str, Any]] = []
    for old_index, slide in enumerate(slides, start=1):
        if not isinstance(slide, dict):
            slide = {}
        item_id = int(slide.get("id") or 0)
        if item_id == deleted_slide_id:
            continue
        new_no = len(next_slides) + 1
        next_slide = dict(slide)
        next_slide["id"] = item_id
        next_slide["slide_no"] = new_no
        next_slide["title"] = default_title_after_reindex(str(next_slide.get("title") or ""), old_index, new_no)
        content = next_slide.get("content")
        if isinstance(content, dict):
            next_content = dict(content)
            for key in ("headline", "statement"):
                if str(next_content.get(key) or "") == default_page_title(old_index):
                    next_content[key] = default_page_title(new_no)
            next_slide["content"] = next_content
        next_slides.append(next_slide)
    return next_slides


def reindex_blueprint_slides_after_insert(
    slides: list, inserted_slide_no: int, inserted_slide: dict
) -> list:
    next_slides: list[dict[str, Any]] = []

    def append_existing(old_index: int, item: Any) -> None:
        if not isinstance(item, dict):
            item = {}
        new_no = len(next_slides) + 1
        next_slide = dict(item)
        next_slide["slide_no"] = new_no
        next_slide["title"] = default_title_after_reindex(str(next_slide.get("title") or ""), old_index, new_no)
        content = next_slide.get("content")
        if isinstance(content, dict):
            next_content = dict(content)
            for key in ("headline", "statement"):
                if str(next_content.get(key) or "") == default_page_title(old_index):
                    next_content[key] = default_page_title(new_no)
            next_slide["content"] = next_content
        next_slides.append(next_slide)

    for old_index, slide in enumerate(slides, start=1):
        if old_index == inserted_slide_no:
            next_slide = dict(inserted_slide)
            next_slide["slide_no"] = inserted_slide_no
            next_slides.append(next_slide)
        append_existing(old_index, slide)
    if inserted_slide_no > len(slides):
        next_slide = dict(inserted_slide)
        next_slide["slide_no"] = inserted_slide_no
        next_slides.append(next_slide)
    return next_slides


def reindex_slide_plan_items(items: list, deleted_slide_id: int, id_key: str) -> list:
    next_items: list[dict[str, Any]] = []
    for old_index, item in enumerate(items, start=1):
        item_id = old_index
        if isinstance(item, dict):
            item_id = int(item.get(id_key) or item.get("id") or old_index)
        if item_id == deleted_slide_id:
            continue
        if not isinstance(item, dict):
            item = {}
        new_no = len(next_items) + 1
        next_item = dict(item)
        next_item[id_key] = item_id
        next_item["slide_no"] = new_no
        next_item["title"] = default_title_after_reindex(str(next_item.get("title") or ""), old_index, new_no)
        next_items.append(next_item)
    _sync_toc_page_numbers(next_items, id_key)
    return next_items


def reindex_slide_plan_items_after_insert(
    items: list, inserted_slide_no: int, inserted_item: dict, id_key: str
) -> list:
    next_items: list[dict[str, Any]] = []

    def append_existing(old_index: int, item: Any) -> None:
        item_id = old_index
        if isinstance(item, dict):
            item_id = int(item.get(id_key) or item.get("id") or old_index)
        if not isinstance(item, dict):
            item = {}
        new_no = len(next_items) + 1
        next_item = dict(item)
        next_item[id_key] = item_id
        next_item["slide_no"] = new_no
        next_item["title"] = default_title_after_reindex(str(next_item.get("title") or ""), old_index, new_no)
        next_items.append(next_item)

    for old_index, item in enumerate(items, start=1):
        item_id = old_index
        if isinstance(item, dict):
            item_id = int(item.get(id_key) or item.get("id") or old_index)
        if old_index == inserted_slide_no:
            next_item = dict(inserted_item)
            next_item["slide_no"] = inserted_slide_no
            next_items.append(next_item)
        append_existing(old_index, item)
    if inserted_slide_no > len(items):
        next_item = dict(inserted_item)
        next_item["slide_no"] = inserted_slide_no
        next_items.append(next_item)
    _sync_toc_page_numbers(next_items, id_key)
    return next_items


def _sync_toc_page_numbers(items: list, id_key: str = "slide_id") -> set[int]:
    page_by_id = {
        int(item.get(id_key) or item.get("id") or 0): index
        for index, item in enumerate(items, start=1)
        if isinstance(item, dict)
    }
    changed: set[int] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("toc_entries"), list):
            continue
        entries = []
        for entry in item["toc_entries"]:
            if not isinstance(entry, dict):
                entries.append(entry)
                continue
            try:
                target_id = int(entry.get("target_slide_id") or 0)
            except (TypeError, ValueError):
                entries.append(entry)
                continue
            if target_id not in page_by_id:
                changed.add(int(item.get(id_key) or item.get("id") or 0))
                continue
            next_entry = dict(entry)
            next_entry["page_no"] = page_by_id[target_id]
            if next_entry != entry:
                changed.add(int(item.get(id_key) or item.get("id") or 0))
            entries.append(next_entry)
        item["toc_entries"] = entries
    return changed


def _changed_toc_slide_ids(before: list, after: list, id_key: str = "slide_id") -> set[int]:
    def by_id(rows: list) -> dict[int, Any]:
        return {
            int(item.get(id_key) or item.get("id") or 0): item.get("toc_entries")
            for item in rows
            if isinstance(item, dict) and isinstance(item.get("toc_entries"), list)
        }

    old, new = by_id(before), by_id(after)
    return {slide_id for slide_id in old.keys() | new.keys() if old.get(slide_id) != new.get(slide_id)}


def _invalidate_changed_toc_pages(target: Path, status: dict, slide_ids: set[int]) -> None:
    if not slide_ids:
        return
    now = datetime.now().strftime("%Y%m%d%H%M%S%f")
    for item in status.get("slides", []):
        if not isinstance(item, dict) or int(item.get("slide_id") or 0) not in slide_ids:
            continue
        slide_id = int(item["slide_id"])
        slide_no = int(item.get("slide_no") or 0)
        item.update({
            "has_svg": False,
            "status": "waiting_codex",
            "qa_status": "not_run",
            "last_error": "目录页码已同步，请重新生成该目录页。",
        })
        if isinstance(item.get("candidate"), dict):
            item["candidate"]["stale"] = True
        archive = target / ".workbench_archive" / "stale-toc" / f"{now}_slide_{slide_id:06d}"
        for folder in ("svg_output", "svg_final"):
            source = target / folder / f"slide_{slide_no:02d}.svg"
            if source.exists():
                destination = archive / folder / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                source.replace(destination)
    status["project_status"] = "svg_partial"


def _slide_artifact_paths(target: Path, slide_no: int) -> list[Path]:
    stem = f"slide_{slide_no:02d}"
    paths = [
        target / folder / f"{stem}{suffix}"
        for folder, suffix in (
            ("svg_output", ".svg"),
            ("svg_final", ".svg"),
            ("agent_tasks", ".md"),
            ("agent_tasks", ".json"),
            ("executor_packets", ".json"),
            ("executor_packets", ".md"),
            ("exports/single-pages", ".pptx"),
        )
    ]
    pages = target / "exports" / "single-pages"
    paths.extend(pages.glob(f"{stem}--*.pptx"))
    paths.extend((target / "revisions" / stem, pages / "_work" / stem))
    return [path for path in paths if path.exists()]


def _move_slide_artifacts(target: Path, old_order: list[int], new_order: list[int]) -> None:
    if old_order == new_order:
        return
    no_by_id = {slide_id: index for index, slide_id in enumerate(old_order, start=1)}
    new_no_by_id = {slide_id: index for index, slide_id in enumerate(new_order, start=1)}
    staged: list[tuple[Path, Path, int, int]] = []
    installed: list[tuple[Path, Path]] = []
    with tempfile.TemporaryDirectory(prefix=".slide-reorder-", dir=target) as temporary:
        stage_root = Path(temporary)
        try:
            for slide_id in old_order:
                old_no = no_by_id[slide_id]
                for source in _slide_artifact_paths(target, old_no):
                    staged_path = stage_root / f"{slide_id}" / source.relative_to(target)
                    staged_path.parent.mkdir(parents=True, exist_ok=True)
                    source.replace(staged_path)
                    staged.append((source, staged_path, old_no, new_no_by_id[slide_id]))
            for source, staged_path, old_no, new_no in staged:
                old_stem, new_stem = f"slide_{old_no:02d}", f"slide_{new_no:02d}"
                relative = source.relative_to(target)
                destination_parts = [
                    part.replace(old_stem, new_stem) if old_stem in part else part
                    for part in relative.parts
                ]
                destination = target.joinpath(*destination_parts)
                if destination.exists():
                    raise FileExistsError(f"Slide artifact destination already exists: {destination}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                staged_path.replace(destination)
                installed.append((staged_path, destination))
        except Exception:
            for staged_path, destination in reversed(installed):
                if destination.exists():
                    destination.replace(staged_path)
            for source, staged_path, _old_no, _new_no in reversed(staged):
                if staged_path.exists():
                    source.parent.mkdir(parents=True, exist_ok=True)
                    staged_path.replace(source)
            raise


def reorder_slides_in_project(target: Path, slide_ids: list[int]) -> dict:
    old_order = migrate_project_slide_identity(target)
    if any(isinstance(slide_id, bool) or not isinstance(slide_id, (int, str)) or not str(slide_id).isdigit() for slide_id in slide_ids):
        raise ValueError("slide_ids must contain only positive integer stable slide IDs.")
    new_order = [int(slide_id) for slide_id in slide_ids]
    if len(new_order) != len(old_order) or set(new_order) != set(old_order):
        raise ValueError("slide_ids must be a complete permutation of the project's stable slide IDs.")
    if new_order == old_order:
        return {"slide_ids": old_order, "toc_pages_updated": [], "status": load_status(target)}

    blueprint_path = target / "blueprint.json"
    blueprint = read_blueprint(target)
    blueprint_by_id = {int(item["id"]): item for item in blueprint["slides"]}
    next_blueprint = deepcopy(blueprint)
    next_blueprint["slides"] = [dict(blueprint_by_id[slide_id]) for slide_id in new_order]
    for slide_no, item in enumerate(next_blueprint["slides"], start=1):
        item["slide_no"] = slide_no
        item["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"

    prepared_structures: list[tuple[Path, dict]] = []
    toc_changed: set[int] = set()
    for path in (target / "slide_visual_plan.json", target / "slide_plan.json"):
        payload = read_json(path, None)
        if payload is None:
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("slides"), list):
            raise ValueError(f"{path.name} must contain a slides list.")
        rows = payload["slides"]
        identities = [int(item.get("slide_id") or item.get("id") or 0) for item in rows if isinstance(item, dict)]
        if len(identities) != len(rows) or set(identities) != set(old_order):
            raise ValueError(f"{path.name} stable slide identities do not match blueprint; reorder is blocked.")
        old_by_id = {identity: row for identity, row in zip(identities, rows)}
        next_payload = deepcopy(payload)
        next_rows = [dict(old_by_id[slide_id]) for slide_id in new_order]
        for slide_no, item in enumerate(next_rows, start=1):
            item["slide_no"] = slide_no
            item["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"
        toc_changed |= _sync_toc_page_numbers(next_rows)
        next_payload["slides"] = next_rows
        prepared_structures.append((path, next_payload))

    status_path = target / "workbench_status.json"
    status = load_status(target)
    if not isinstance(status, dict) or not isinstance(status.get("slides"), list):
        raise ValueError("workbench_status.json slides do not match blueprint; reorder is blocked.")
    status_ids = [int(item.get("slide_id") or 0) for item in status["slides"] if isinstance(item, dict)]
    if len(status_ids) != len(old_order) or set(status_ids) != set(old_order):
        raise ValueError("workbench_status.json stable slide identities do not match blueprint; reorder is blocked.")
    status_by_id = {int(item["slide_id"]): item for item in status["slides"]}
    next_status = deepcopy(status)
    next_status["slides"] = [dict(status_by_id[slide_id]) for slide_id in new_order]
    for slide_no, item in enumerate(next_status["slides"], start=1):
        item["slide_no"] = slide_no
        item["svg_path"] = f"svg_output/slide_{slide_no:02d}.svg"
        if int(item.get("slide_id") or 0) in toc_changed:
            item["has_svg"] = False
            item["status"] = "waiting_codex"
            item["qa_status"] = "not_run"
            item["last_error"] = "目录页页码已同步，请重新生成该目录页。"
            if isinstance(item.get("candidate"), dict):
                item["candidate"]["stale"] = True
    next_status["slide_count"] = len(new_order)
    next_status["project_status"] = "svg_partial" if any(not item.get("has_svg") for item in next_status["slides"]) else "svg_ready"
    export = next_status.setdefault("export", {})
    if isinstance(export, dict):
        export.update({"status": "not_ready", "ready": False, "pptx_path": "", "last_returncode": None, "last_error": "页面顺序已更改，请重新检查并导出 PPT。"})

    backups = {path: path.read_bytes() for path in [blueprint_path, *(path for path, _ in prepared_structures), status_path] if path.exists()}
    _move_slide_artifacts(target, old_order, new_order)
    try:
        write_json(blueprint_path, next_blueprint)
        for path, payload in prepared_structures:
            write_json(path, payload)
        apply_formal_planning_status(next_status, run_formal_planning(target))
        save_status(target, next_status)
    except Exception:
        _move_slide_artifacts(target, new_order, old_order)
        for path, content in backups.items():
            path.write_bytes(content)
        raise

    clear_stale_delivery_artifacts(target)
    for slide_id in toc_changed:
        slide_no = new_order.index(slide_id) + 1
        archived = target / ".workbench_archive" / "stale-toc" / f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_slide_{slide_id:06d}"
        for folder in ("svg_output", "svg_final"):
            source = target / folder / f"slide_{slide_no:02d}.svg"
            if source.exists():
                destination = archived / folder / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                source.replace(destination)
    add_event(next_status, "slides_reordered", "Page order updated by stable slide identity.")
    save_status(target, next_status)
    return {"slide_ids": new_order, "toc_pages_updated": sorted(toc_changed), "status": next_status}


def reindex_status_slides(target: Path, status_slides: list, deleted_slide_id: int) -> list:
    def slide_svg_exists(slide_num: int) -> bool:
        output_svg = target / "svg_output" / f"slide_{slide_num:02d}.svg"
        final_svg = target / "svg_final" / f"slide_{slide_num:02d}.svg"
        return output_svg.exists() or final_svg.exists()

    next_slides: list[dict[str, Any]] = []
    for old_index, slide in enumerate(status_slides, start=1):
        item_id = old_index
        if isinstance(slide, dict):
            item_id = int(slide.get("slide_id") or old_index)
        if item_id == deleted_slide_id:
            continue
        if not isinstance(slide, dict):
            slide = {}
        new_no = len(next_slides) + 1
        next_slide = dict(slide)
        next_slide["slide_id"] = item_id
        next_slide["slide_no"] = new_no
        next_slide["title"] = default_title_after_reindex(str(next_slide.get("title") or ""), old_index, new_no)
        next_slide["svg_path"] = f"svg_output/slide_{new_no:02d}.svg"
        next_slide["has_svg"] = slide_svg_exists(new_no)
        if not next_slide["has_svg"]:
            next_slide["qa_status"] = "not_run"
            if next_slide.get("status") not in {"waiting_prompt"}:
                next_slide["status"] = "waiting_codex"
            next_slide["last_error"] = ""
        next_slides.append(next_slide)
    return next_slides


def reindex_status_slides_after_insert(
    target: Path, status_slides: list, inserted_slide_no: int, inserted_status: dict
) -> list:
    def slide_svg_exists(slide_num: int) -> bool:
        output_svg = target / "svg_output" / f"slide_{slide_num:02d}.svg"
        final_svg = target / "svg_final" / f"slide_{slide_num:02d}.svg"
        return output_svg.exists() or final_svg.exists()

    next_slides: list[dict[str, Any]] = []

    def append_existing(old_index: int, item: Any) -> None:
        item_id = old_index
        if isinstance(item, dict):
            item_id = int(item.get("slide_id") or old_index)
        if not isinstance(item, dict):
            item = {}
        new_no = len(next_slides) + 1
        next_slide = dict(item)
        next_slide["slide_id"] = item_id
        next_slide["slide_no"] = new_no
        next_slide["title"] = default_title_after_reindex(str(next_slide.get("title") or ""), old_index, new_no)
        next_slide["svg_path"] = f"svg_output/slide_{new_no:02d}.svg"
        next_slide["has_svg"] = slide_svg_exists(new_no)
        if not next_slide["has_svg"]:
            next_slide["qa_status"] = "not_run"
            if next_slide.get("status") not in {"waiting_prompt"}:
                next_slide["status"] = "waiting_codex"
            next_slide["last_error"] = ""
        next_slides.append(next_slide)

    for old_index, slide in enumerate(status_slides, start=1):
        item_id = old_index
        if isinstance(slide, dict):
            item_id = int(slide.get("slide_id") or old_index)
        if old_index == inserted_slide_no:
            next_slide = dict(inserted_status)
            next_slide["slide_no"] = inserted_slide_no
            next_slide["svg_path"] = f"svg_output/slide_{inserted_slide_no:02d}.svg"
            next_slide["has_svg"] = False
            next_slides.append(next_slide)
        append_existing(old_index, slide)
    if inserted_slide_no > len(status_slides):
        next_slide = dict(inserted_status)
        next_slide["slide_no"] = inserted_slide_no
        next_slide["svg_path"] = f"svg_output/slide_{inserted_slide_no:02d}.svg"
        next_slide["has_svg"] = False
        next_slides.append(next_slide)
    return next_slides


def migrate_project_slide_identity(target: Path) -> list[int]:
    blueprint = read_blueprint(target)
    blueprint_slides = blueprint.get("slides")
    if not isinstance(blueprint_slides, list):
        raise ValueError("blueprint.json slides must be a list.")
    slide_ids: list[int] = []
    for slide in blueprint_slides:
        if not isinstance(slide, dict) or isinstance(slide.get("id"), bool):
            raise ValueError("Stable slide identity is missing or invalid; insert/delete is blocked.")
        try:
            slide_id = int(slide.get("id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Stable slide identity is missing or invalid; insert/delete is blocked.") from exc
        if slide_id < 1 or slide_id in slide_ids:
            raise ValueError("Stable slide identity is duplicated or invalid; insert/delete is blocked.")
        slide_ids.append(slide_id)

    prepared_blueprint = deepcopy(blueprint)
    prepared_blueprint_slides = prepared_blueprint["slides"]
    blueprint_changed = False
    for slide_no, slide in enumerate(prepared_blueprint_slides, start=1):
        if slide.get("slide_no") != slide_no:
            slide["slide_no"] = slide_no
            blueprint_changed = True

    structures = [
        (target / "slide_visual_plan.json", "slide_id"),
        (target / "slide_plan.json", "slide_id"),
    ]
    prepared_structures: list[tuple[Path, dict, bool]] = []
    for path, id_key in structures:
        payload = read_json(path, None)
        if payload is None:
            continue
        if not isinstance(payload, dict):
            raise ValueError(f"{path.name} must contain an object.")
        items = payload.get("slides") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError(f"{path.name} slides must be a list.")
        item_ids: list[int] = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f"{path.name} stable slide identities do not match blueprint; insert/delete is blocked.")
            try:
                item_ids.append(int(item.get(id_key) or item.get("id") or 0))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"{path.name} stable slide identities do not match blueprint; insert/delete is blocked."
                ) from exc
        if item_ids != slide_ids:
            raise ValueError(f"{path.name} stable slide identities do not match blueprint; insert/delete is blocked.")
        prepared_payload = deepcopy(payload)
        changed = False
        for slide_no, item in enumerate(prepared_payload["slides"], start=1):
            if item.get("slide_no") != slide_no:
                item["slide_no"] = slide_no
                changed = True
        prepared_structures.append((path, prepared_payload, changed))

    status = load_status(target)
    prepared_status: dict | None = None
    status_changed = False
    if status:
        if not isinstance(status, dict):
            raise ValueError("workbench_status.json must contain an object.")
        items = status.get("slides")
        if not isinstance(items, list):
            raise ValueError("workbench_status.json slides must be a list.")
        item_ids: list[int] = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("workbench_status.json stable slide identities do not match blueprint; insert/delete is blocked.")
            try:
                item_ids.append(int(item.get("slide_id") or 0))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "workbench_status.json stable slide identities do not match blueprint; insert/delete is blocked."
                ) from exc
        if item_ids != slide_ids:
            raise ValueError("workbench_status.json stable slide identities do not match blueprint; insert/delete is blocked.")
        prepared_status = deepcopy(status)
        for slide_no, item in enumerate(prepared_status["slides"], start=1):
            if item.get("slide_no") != slide_no:
                item["slide_no"] = slide_no
                status_changed = True
            expected_path = f"svg_output/slide_{slide_no:02d}.svg"
            if item.get("svg_path") != expected_path:
                item["svg_path"] = expected_path
                status_changed = True

    if blueprint_changed:
        write_json(target / "blueprint.json", prepared_blueprint)
    for path, payload, changed in prepared_structures:
        if changed:
            write_json(path, payload)
    if status_changed and prepared_status is not None:
        save_status(target, prepared_status)
    return slide_ids


def clear_stale_delivery_artifacts(target: Path) -> None:
    remove_path(target / "exports" / "output-native.pptx")
    remove_path(target / "exports" / "output.pptx")
    for qa_name in ("report.md", "report.json", "contact-sheet.png", "repair_plan.json"):
        remove_path(target / "qa" / qa_name)


def delete_slide_from_project(target: Path, slide_id: int) -> dict:
    migrate_project_slide_identity(target)
    blueprint = read_blueprint(target)
    slides = blueprint.get("slides")
    if not isinstance(slides, list):
        raise ValueError("blueprint.json slides must be a list.")
    deleted_index = next(
        (index for index, item in enumerate(slides) if isinstance(item, dict) and int(item.get("id") or 0) == slide_id),
        None,
    )
    if deleted_index is None:
        raise ValueError("slide id does not exist in blueprint.")
    deleted_slide_no = deleted_index + 1

    archive_path = archive_deleted_slide_artifacts(target, deleted_slide_no)
    delete_slide_artifacts(target, deleted_slide_no)
    for old_no in range(deleted_slide_no + 1, len(slides) + 1):
        rename_slide_artifacts(target, old_no, old_no - 1)

    blueprint["slides"] = reindex_blueprint_slides(slides, slide_id)
    write_json(target / "blueprint.json", blueprint)

    visual_path = target / "slide_visual_plan.json"
    visual_plan = read_json(visual_path, {})
    old_visual_slides = visual_plan.get("slides", []) if isinstance(visual_plan, dict) else []
    if isinstance(visual_plan, dict):
        visual_slides = visual_plan.get("slides")
        if isinstance(visual_slides, list):
            visual_plan["slides"] = reindex_slide_plan_items(visual_slides, slide_id, "slide_id")
            write_json(visual_path, visual_plan)
    toc_changed = _changed_toc_slide_ids(old_visual_slides, visual_plan.get("slides", []) if isinstance(visual_plan, dict) else [])

    slide_plan_path = target / "slide_plan.json"
    slide_plan = read_json(slide_plan_path, {})
    if isinstance(slide_plan, dict):
        slide_plan_items = slide_plan.get("slides")
        if isinstance(slide_plan_items, list):
            slide_plan["slides"] = reindex_slide_plan_items(slide_plan_items, slide_id, "slide_id")
            write_json(slide_plan_path, slide_plan)

    clear_stale_delivery_artifacts(target)
    status = load_status(target) or build_initial_status_from_blueprint(target.name, target)
    status_slides = status.setdefault("slides", [])
    if not isinstance(status_slides, list):
        raise ValueError("workbench_status.json slides must be a list.")
    status["slides"] = reindex_status_slides(target, status_slides, slide_id)
    status["slide_count"] = len(status["slides"])
    status["project_status"] = "svg_partial" if status["slides"] else "project_created"
    _invalidate_changed_toc_pages(target, status, toc_changed)
    export = status.setdefault("export", {})
    if isinstance(export, dict):
        export["status"] = "not_ready"
        export["ready"] = False
        export["pptx_path"] = ""
        export["last_returncode"] = None
        export["last_error"] = "页面已删除，请重新生成或导出 PPT。"
    status["recommended_next_action"] = {
        "key": "auto_generate" if any(not item.get("has_svg") for item in status["slides"]) else "qa_slide",
        "label": "继续生成页面" if any(not item.get("has_svg") for item in status["slides"]) else "检查页面",
        "detail": "页面已删除，后续页已前移。请继续生成或检查页面。",
    }
    apply_formal_planning_status(status, run_formal_planning(target))
    add_event(status, "slide_deleted", f"Slide {slide_id} archived and following slides reindexed.")
    save_status(target, status)
    if status["slides"]:
        selected_index = min(deleted_index, len(status["slides"]) - 1)
        selected_slide_id = int(status["slides"][selected_index].get("slide_id") or 0)
    else:
        selected_slide_id = 1
    return {
        "deleted_slide_id": slide_id,
        "deleted_slide_no": deleted_slide_no,
        "selected_slide_id": selected_slide_id,
        "slide_count": len(status["slides"]),
        "archive_path": archive_path,
        "status": status,
    }


def append_slide_to_project(
    target: Path,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    new_slide_id: int | None = None,
) -> dict:
    page_type = require_page_type(page_type)
    content_handling = normalize_content_handling(content_handling)
    page_style = normalize_page_style(page_style)
    status = load_status(target) or build_initial_status_from_blueprint(target.name, target)
    if is_true_single_page_workflow(status):
        raise ValueError("单页任务只能保留 1 页。需要多页 PPT 时，请新建多页任务。")
    existing_ids = migrate_project_slide_identity(target)
    blueprint = read_blueprint(target)
    slides = blueprint.setdefault("slides", [])
    if not isinstance(slides, list):
        raise ValueError("blueprint.json slides must be a list.")
    slide_no = len(slides) + 1
    slide_id = int(new_slide_id or (max(existing_ids, default=0) + 1))
    if slide_id in existing_ids or slide_id < 1:
        raise ValueError("new slide_id must be a positive unused stable identity.")
    clean_prompt = normalize_submission_prompt(prompt)
    clean_title = normalize_page_title(slide_no, title, clean_prompt)
    slides.append(
        build_page_slide(
            slide_id, page_type, clean_title, clean_prompt, content_handling, page_style, slide_no=slide_no
        )
    )
    write_json(target / "blueprint.json", blueprint)

    visual_path = target / "slide_visual_plan.json"
    visual_plan = read_json(visual_path, {})
    if not isinstance(visual_plan, dict):
        visual_plan = {}
    visual_slides = visual_plan.setdefault("slides", [])
    if not isinstance(visual_slides, list):
        raise ValueError("slide_visual_plan.json slides must be a list.")
    visual_slides.append(
        build_page_visual_plan(
            slide_id, page_type, clean_title, clean_prompt, content_handling, page_style, slide_no=slide_no
        )
    )
    write_json(visual_path, visual_plan)

    if str(status.get("deck_type") or "").strip() == "single":
        status["deck_type"] = "multi"
        status["workflow_mode"] = "prompt_deck"
        status["workflow_label"] = "一句话生成 PPT"
        status["route_id"] = "multi_consulting_free"
        status["route_label"] = "多页咨询风自由设计路径"
    status_slides = status.setdefault("slides", [])
    if not isinstance(status_slides, list):
        raise ValueError("workbench_status.json slides must be a list.")
    status_slides.append(
        build_page_status(
            slide_id, page_type, clean_title, clean_prompt, content_handling, page_style, slide_no=slide_no
        )
    )
    status["slide_count"] = len(status_slides)
    apply_formal_planning_status(status, run_formal_planning(target))
    add_event(status, "slide_appended", f"Slide {slide_id} appended.")
    save_status(target, status)
    return {"slide_id": slide_id, "slide_count": len(status_slides), "status": status_slides[-1]}


def insert_slide_after_project(
    target: Path,
    after_slide_id: int,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    new_slide_id: int | None = None,
) -> dict:
    page_type = require_page_type(page_type)
    content_handling = normalize_content_handling(content_handling)
    page_style = normalize_page_style(page_style)
    status = load_status(target) or build_initial_status_from_blueprint(target.name, target)
    if is_true_single_page_workflow(status):
        raise ValueError("单页任务只能保留 1 页。需要多页 PPT 时，请新建多页任务。")
    existing_ids = migrate_project_slide_identity(target)
    blueprint = read_blueprint(target)
    slides = blueprint.get("slides")
    if not isinstance(slides, list):
        raise ValueError("blueprint.json slides must be a list.")
    after_index = next(
        (index for index, item in enumerate(slides) if isinstance(item, dict) and int(item.get("id") or 0) == after_slide_id),
        None,
    )
    if after_index is None:
        raise ValueError("insert position does not exist in blueprint.")

    inserted_slide_no = after_index + 2
    inserted_slide_id = int(new_slide_id or (max(existing_ids, default=0) + 1))
    if inserted_slide_id in existing_ids or inserted_slide_id < 1:
        raise ValueError("new slide_id must be a positive unused stable identity.")
    for old_no in range(len(slides), inserted_slide_no - 1, -1):
        rename_slide_artifacts(target, old_no, old_no + 1)

    clean_prompt = normalize_submission_prompt(prompt)
    clean_title = normalize_page_title(inserted_slide_no, title, clean_prompt)
    inserted_slide = build_page_slide(
        inserted_slide_id,
        page_type,
        clean_title,
        clean_prompt,
        content_handling,
        page_style,
        slide_no=inserted_slide_no,
    )
    blueprint["slides"] = reindex_blueprint_slides_after_insert(slides, inserted_slide_no, inserted_slide)
    write_json(target / "blueprint.json", blueprint)

    inserted_visual = build_page_visual_plan(
        inserted_slide_id,
        page_type,
        clean_title,
        clean_prompt,
        content_handling,
        page_style,
        slide_no=inserted_slide_no,
    )
    visual_path = target / "slide_visual_plan.json"
    visual_plan = read_json(visual_path, {})
    old_visual_slides = visual_plan.get("slides", []) if isinstance(visual_plan, dict) else []
    if not isinstance(visual_plan, dict):
        visual_plan = {}
    visual_slides = visual_plan.setdefault("slides", [])
    if not isinstance(visual_slides, list):
        raise ValueError("slide_visual_plan.json slides must be a list.")
    visual_plan["slides"] = reindex_slide_plan_items_after_insert(
        visual_slides, inserted_slide_no, inserted_visual, "slide_id"
    )
    toc_changed = _changed_toc_slide_ids(old_visual_slides, visual_plan["slides"])
    write_json(visual_path, visual_plan)

    slide_plan_path = target / "slide_plan.json"
    slide_plan = read_json(slide_plan_path, {})
    if isinstance(slide_plan, dict):
        slide_plan_items = slide_plan.get("slides")
        if isinstance(slide_plan_items, list):
            slide_plan["slides"] = reindex_slide_plan_items_after_insert(
                slide_plan_items, inserted_slide_no, inserted_visual, "slide_id"
            )
            write_json(slide_plan_path, slide_plan)

    clear_stale_delivery_artifacts(target)
    if str(status.get("deck_type") or "").strip() == "single":
        status["deck_type"] = "multi"
        status["workflow_mode"] = "prompt_deck"
        status["workflow_label"] = "一句话生成 PPT"
        status["route_id"] = "multi_consulting_free"
        status["route_label"] = "多页咨询风自由设计路径"
    status_slides = status.setdefault("slides", [])
    if not isinstance(status_slides, list):
        raise ValueError("workbench_status.json slides must be a list.")
    inserted_status = build_page_status(
        inserted_slide_id,
        page_type,
        clean_title,
        clean_prompt,
        content_handling,
        page_style,
        slide_no=inserted_slide_no,
    )
    status["slides"] = reindex_status_slides_after_insert(
        target, status_slides, inserted_slide_no, inserted_status
    )
    status["slide_count"] = len(status["slides"])
    status["project_status"] = "svg_partial"
    _invalidate_changed_toc_pages(target, status, toc_changed)
    export = status.setdefault("export", {})
    if isinstance(export, dict):
        export["status"] = "not_ready"
        export["ready"] = False
        export["pptx_path"] = ""
        export["last_returncode"] = None
        export["last_error"] = "页面已插入，请生成新页面并重新导出 PPT。"
    status["recommended_next_action"] = {
        "key": "auto_generate",
        "label": "继续生成页面",
        "detail": "页面已插入，请填写或生成新页面。",
    }
    apply_formal_planning_status(status, run_formal_planning(target))
    add_event(status, "slide_inserted", f"Slide {inserted_slide_id} inserted after slide {after_slide_id}.")
    save_status(target, status)
    return {
        "slide_id": inserted_slide_id,
        "slide_no": inserted_slide_no,
        "slide_count": len(status["slides"]),
        "status": inserted_status,
    }


def update_page_authoring_evidence(
    target: Path,
    slide_id: int,
    page_type: str,
    title: str,
    prompt: str,
    content_handling: str = DEFAULT_CONTENT_HANDLING,
    page_style: str = DEFAULT_PAGE_STYLE,
    *,
    replace_content: bool | None = None,
    iteration_note: str = "",
) -> tuple[dict, int]:
    page_type = require_page_type(page_type)
    content_handling = normalize_content_handling(content_handling)
    page_style = normalize_page_style(page_style)
    migrate_project_slide_identity(target)
    blueprint = read_blueprint(target)
    slides = blueprint.get("slides")
    if not isinstance(slides, list):
        raise ValueError("slide id does not exist in blueprint.")
    slide_index = next(
        (index for index, item in enumerate(slides) if isinstance(item, dict) and int(item.get("id") or 0) == slide_id),
        None,
    )
    if slide_index is None:
        raise ValueError("slide id does not exist in blueprint.")
    slide_no = slide_index + 1
    clean_prompt = normalize_submission_prompt(prompt)
    clean_title = normalize_page_title(slide_no, title, clean_prompt)
    status = load_status(target) or build_initial_status_from_blueprint(target.name, target)
    status_slides = status.setdefault("slides", [])
    if not isinstance(status_slides, list):
        raise ValueError("workbench_status.json slides must be a list.")
    slide = slides[slide_index]
    if not isinstance(slide, dict):
        slide = {}
        slides[slide_index] = slide
    status_item = next((item for item in status_slides if int(item.get("slide_id") or 0) == slide_id), None)
    blueprint_prompt = normalize_submission_prompt(str(slide.get("prompt") or ""))
    if blueprint_prompt:
        prior_prompt = blueprint_prompt
    elif isinstance(status_item, dict) and "prompt" in status_item:
        prior_prompt_source = status_item.get("prompt", "")
        prior_prompt = normalize_submission_prompt(str(prior_prompt_source or ""))
    else:
        prior_prompt = blueprint_prompt
    if replace_content is None:
        status_prompt = normalize_submission_prompt(
            str((status_item.get("prompt") if isinstance(status_item, dict) else "") or "")
        )
        if clean_prompt == status_prompt and clean_prompt != prior_prompt:
            clean_prompt = prior_prompt
        replace_content = clean_prompt != prior_prompt
    slide_content = slide.get("content")
    current_content: dict[str, Any] = slide_content if isinstance(slide_content, dict) else {}
    if replace_content:
        next_content = build_blueprint_content_fields(clean_title, clean_prompt)
        for key in (
            "claims",
            "claim_boundary",
            "acceptance_criteria",
            "visual_intent",
            "narrative_intent",
            "conclusion",
            "evidence",
            "content_blocks",
        ):
            slide.pop(key, None)
    else:
        next_content = {**build_blueprint_content_fields(clean_title, clean_prompt), **current_content}
        if clean_title != str(slide.get("title") or "").strip():
            next_content["headline"] = clean_title
    slide.update(
        {
            "id": int(slide.get("id") or slide_id),
            "title": clean_title,
            "layout_tag": str(slide.get("layout_tag") or DEFAULT_LAYOUT_TAG),
            "page_type": page_type,
            "content_handling": content_handling,
            "page_style": page_style,
            "narrative_intent": (
                "Present this page clearly as part of a progressively authored deck."
                if replace_content
                else str(
                    slide.get("narrative_intent")
                    or "Present this page clearly as part of a progressively authored deck."
                )
            ),
            "content_density": str(slide.get("content_density") or "medium"),
            "content": next_content,
        }
    )
    if replace_content:
        slide["prompt"] = clean_prompt
        slide.pop("features", None)
        slide.pop("visual_page_type", None)
        slide["layout_hint"] = str(slide.get("layout_tag") or DEFAULT_LAYOUT_TAG)
        slide["content_density"] = "medium"
    write_json(target / "blueprint.json", blueprint)

    visual_path = target / "slide_visual_plan.json"
    visual_plan = read_json(visual_path, {})
    if not isinstance(visual_plan, dict):
        visual_plan = {}
    visual_slides = visual_plan.setdefault("slides", [])
    if not isinstance(visual_slides, list):
        raise ValueError("slide_visual_plan.json slides must be a list.")
    visual_item: dict[str, Any] | None = next(
        (
            item
            for item in visual_slides
            if isinstance(item, dict) and int(item.get("slide_id") or item.get("id") or 0) == slide_id
        ),
        None,
    )
    if visual_item is None:
        visual_slides.append(
            build_page_visual_plan(
                slide_id,
                page_type,
                clean_title,
                clean_prompt,
                content_handling,
                page_style,
                slide_no=slide_no,
            )
        )
    else:
        next_visual = build_page_visual_plan(
            slide_id,
            page_type,
            clean_title,
            clean_prompt,
            content_handling,
            page_style,
            mode="update_page",
            slide_no=slide_no,
        )
        if replace_content:
            next_visual.update(
                {
                    key: value
                    for key, value in visual_item.items()
                    if key
                    in {
                        "layout_tag",
                        "scene_route",
                        "execution",
                        "execution_policy",
                        "reference_slides",
                        "template_reference_principles",
                        "section_rhythm_role",
                        "source_refs",
                    }
                }
            )
        else:
            next_visual.update(
                {
                    key: value
                    for key, value in visual_item.items()
                    if key
                    not in {
                        "slide_id",
                        "title",
                        "page_type",
                        "content_handling",
                        "page_style",
                        "layout_tag",
                        "visual_brief",
                        "page_type_decision",
                        "circle_role",
                        "selected_archetype",
                        "visual_archetype",
                        "composition_intent",
                        "hierarchy_strategy",
                        "rhythm_role",
                        "argument_pattern",
                        "proof_objects",
                        "variation_rule",
                        "layout_objective",
                        "density_budget",
                        "dominance_map",
                        "must_keep_claims",
                        "visual_contract",
                        "page_prompt_pattern",
                    }
                }
            )
        next_visual["slide_id"] = slide_id
        next_visual["title"] = clean_title
        next_visual["page_type"] = page_type
        next_visual["content_handling"] = content_handling
        next_visual["page_style"] = page_style
        next_visual["layout_tag"] = str(visual_item.get("layout_tag") or slide.get("layout_tag") or DEFAULT_LAYOUT_TAG)
        next_visual["visual_brief"] = compact_page_body(clean_prompt, 420) or DEFAULT_VISUAL_BRIEF
        next_visual["execution_policy"] = visual_item.get("execution_policy") or next_visual["execution_policy"]
        visual_item.clear()
        visual_item.update(next_visual)
    write_json(visual_path, visual_plan)

    effective_prompt = merge_iteration_note(clean_prompt, iteration_note)
    status_item = next((item for item in status_slides if int(item.get("slide_id") or 0) == slide_id), None)
    if status_item is None:
        status_item = build_page_status(
            slide_id,
            page_type,
            clean_title,
            effective_prompt,
            content_handling,
            page_style,
            slide_no=slide_no,
        )
        status_slides.append(status_item)
    else:
        status_item.update(
            {
                "title": clean_title,
                "page_type": page_type,
                "content_handling": content_handling,
                "page_style": page_style,
                "prompt": effective_prompt,
                "status": "waiting_codex",
                "slide_no": slide_no,
                "svg_path": f"svg_output/slide_{slide_no:02d}.svg",
                "has_svg": (target / "svg_output" / f"slide_{slide_no:02d}.svg").exists(),
                "qa_status": "not_run",
                "last_error": "",
            }
        )
        status_item.setdefault("revision_count", 0)
    status["slide_count"] = len(status_slides)
    apply_formal_planning_status(status, run_formal_planning(target))
    return status, len(slides)


def repair_budget_overload(target: Path, slide_ids: list[int] | None = None) -> dict:
    blueprint = read_blueprint(target)
    slides = blueprint.get("slides")
    if not isinstance(slides, list):
        raise ValueError("blueprint.json slides must be a list.")

    selected = {int(item) for item in (slide_ids or []) if int(item) > 0}
    updated_slides: list[int] = []
    for index, slide in enumerate(slides, start=1):
        if selected and index not in selected:
            continue
        if not isinstance(slide, dict):
            continue
        raw_content = slide.get("content")
        content: dict[str, Any] = raw_content if isinstance(raw_content, dict) else {}
        title = str(slide.get("title") or content.get("headline") or f"Slide {index}").strip()
        source_prompt = str(content.get("body") or content.get("support") or title)
        next_content = {**content, **build_blueprint_content_fields(title, source_prompt)}
        if content != next_content:
            slide["content"] = next_content
            updated_slides.append(index)

    if not updated_slides:
        return {"updated_slides": [], "slide_count": len(slides)}

    write_json(target / "blueprint.json", blueprint)

    visual_path = target / "slide_visual_plan.json"
    visual_plan = read_json(visual_path, {})
    if isinstance(visual_plan, dict):
        visual_slides = visual_plan.get("slides")
        if isinstance(visual_slides, list):
            for item in visual_slides:
                if not isinstance(item, dict):
                    continue
                sid = int(item.get("slide_id") or item.get("id") or 0)
                if sid <= 0 or sid not in updated_slides:
                    continue
                item["visual_brief"] = compact_page_body(str(item.get("visual_brief") or ""), 420) or DEFAULT_VISUAL_BRIEF
            write_json(visual_path, visual_plan)

    status = load_status(target) or build_initial_status_from_blueprint(target.name, target)
    apply_formal_planning_status(status, run_formal_planning(target))
    add_event(
        status,
        "budget_repaired",
        f"Compacted blueprint text budget for slides: {', '.join(str(item) for item in updated_slides)}.",
    )
    save_status(target, status)
    return {"updated_slides": updated_slides, "slide_count": len(slides)}
