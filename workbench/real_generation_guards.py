from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path
from typing import Any

from workbench import deck_facts
from workbench.content_planning import (
    COMPLETION_STATE_ASSERTION_KIND,
    assertion_target_matches,
    result_state_assertions,
    result_state_assertions_by_clause,
)


MOJIBAKE_TOKENS = ("????", "mojibake", "鈥", "銆", "锟", "�")
PLACEHOLDER_SVG_MARKERS = (
    "template_id=workbench-poc",
    "占位页，仅用于流程校验",
    "工作台流程校验页",
)
# Slice A（#158）只读观测：画布把动作写成完成态、而页级依据与 deck thesis 都给不出该结果态。
# 只进 reasons/计数，永不参与 blocked。
UNGROUNDED_COMPLETION_REASON_CODE = "ungrounded_completion_state"
UNGROUNDED_COMPLETION_RISK_LIMIT = 24
# 命中记录必须有界且“截断可看见”：超限即置 truncated 标志并给出原文/候选总数。
UNGROUNDED_COMPLETION_CLAUSE_CHAR_LIMIT = 80
UNGROUNDED_COMPLETION_GROUNDING_TARGET_LIMIT = 5
_PAGE_CLAIM_KEYS = ("claims", "must_keep_claims")
_PAGE_ID_KEYS = ("slide_no", "id", "slide_id")
_THESIS_GROUNDING_SOURCE = "outline.md:deck_thesis"
_SVG_TEXT_BLOCK_RE = re.compile(r"<text\b[^>]*>(.*?)</text>", re.I | re.S)
_SVG_MARKUP_RE = re.compile(r"<[^>]+>")


def _find_mojibake_tokens(text: str) -> list[str]:
    hits: list[str] = []
    for token in MOJIBAKE_TOKENS:
        if token and token in text:
            hits.append(token)
    return hits


def _is_placeholder_svg(svg_text: str) -> bool:
    folded = str(svg_text or "").lower()
    for marker in PLACEHOLDER_SVG_MARKERS:
        if marker and marker.lower() in folded:
            return True
    return False


def _dedupe_keep_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        key = str(item or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def _svg_visible_text(svg_text: str) -> str:
    """Reader-visible canvas copy only: text nodes with markup and entities resolved."""
    blocks = [_SVG_MARKUP_RE.sub("\n", block.group(1)) for block in _SVG_TEXT_BLOCK_RE.finditer(svg_text or "")]
    return unescape("\n".join(blocks))


def _json_slide_items(text: str | None) -> list[dict[str, Any]] | None:
    """既有 per-page 计划条目；None 表示依据本身读不到（缺文件/坏 JSON），不是“没有依据”。"""
    if not text:
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    slides = payload.get("slides") if isinstance(payload, dict) else payload
    if not isinstance(slides, list):
        return None
    return [item for item in slides if isinstance(item, dict)]


def _slide_item_for_number(items: list[dict[str, Any]], slide_no: int) -> dict[str, Any] | None:
    for item in items:
        for key in _PAGE_ID_KEYS:
            if str(item.get(key) or "").strip() == str(slide_no):
                return item
    return None


def _page_grounding_entries(
    items: list[dict[str, Any]] | None,
    slide_no: int,
    artifact: str,
) -> list[tuple[str, str]]:
    """页级依据只取既有 claims / must_keep_claims，并带上来源标签；缺失就是空列表，不猜默认值。"""
    if not items:
        return []
    item = _slide_item_for_number(items, slide_no)
    if item is None:
        return []
    entries: list[tuple[str, str]] = []
    for key in _PAGE_CLAIM_KEYS:
        value = item.get(key)
        if not isinstance(value, list):
            continue
        for entry in value:
            text = str(entry or "").strip()
            if text:
                entries.append((f"{artifact}:{key}", text))
    return entries


def _ungrounded_completion_records(
    slide_no: int,
    svg_text: str,
    grounding_texts: list[str],
    grounding_sources: list[str],
    thesis_available: bool,
) -> list[dict[str, Any]]:
    """画布上的完成态断言里，依据给不出同一结果态的那几条；每条都自带可归因的比对现场。

    记录只描述“抽取比对现场”，不判真假、也不分类。Slice A 实测到的四类过报机制（a/b/c/d）连同各自的
    真实例子字符串写在 `workbench/tests/test_real_generation_guards_observability.py` 的模块 docstring
    里（单一标注处，含每条的现状判定词与实测现场）。Slice A2 用通用抽取规则收掉了 a/b/c（助词「了」、
    情态前缀扩展、target 字符类）。d 仍是已知过报，但它的机制不是“版式标签无分隔拼接”：复核实测该
    子句本身就是一个完整独立的 `<text>` 节点（无 `<tspan>`、未截断），切句层既没有可切的边界也就没有
    可修的规则；真缺口在比对层——画布与依据把同一结果态写成不同组成顺序，单向归一包含匹配对不上。
    因此 d 的 owner 是比对层与上游“动词前置的 KPI 标题写法”，不属切句层；本 Gate 不许放宽匹配判据，
    d 的命中继续原样上报。全部规则只作用于观测口径，规划校验走的是默认参数。
    """
    canvas = [
        (clause, kind, target)
        for clause, assertions in result_state_assertions_by_clause(_svg_visible_text(svg_text))
        for kind, target in assertions
        if kind == COMPLETION_STATE_ASSERTION_KIND
    ]
    if not canvas:
        return []
    supported = [
        (kind, target)
        for kind, target in result_state_assertions("\n".join(grounding_texts))
        if kind == COMPLETION_STATE_ASSERTION_KIND
    ]

    records: list[dict[str, Any]] = []
    for clause, kind, target in canvas:
        if any(
            source_kind == kind and assertion_target_matches(target, source_target)
            for source_kind, source_target in supported
        ):
            continue
        candidates = _dedupe_keep_order(
            [source_target for source_kind, source_target in supported if source_kind == kind]
        )
        shown = candidates[:UNGROUNDED_COMPLETION_GROUNDING_TARGET_LIMIT]
        records.append(
            {
                "slide_no": slide_no,
                "kind": kind,
                "target": target,
                "clause": clause[:UNGROUNDED_COMPLETION_CLAUSE_CHAR_LIMIT],
                "clause_char_count": len(clause),
                "clause_truncated": len(clause) > UNGROUNDED_COMPLETION_CLAUSE_CHAR_LIMIT,
                "thesis_available": thesis_available,
                "grounding_sources": list(grounding_sources),
                "grounding_same_kind_target_count": len(candidates),
                "grounding_same_kind_targets": shown,
                "grounding_same_kind_targets_truncated": (
                    len(candidates) > UNGROUNDED_COMPLETION_GROUNDING_TARGET_LIMIT
                ),
            }
        )
    return records


def _collect_ungrounded_completion_observation(
    svg_text_by_slide: dict[int, str],
    artifact_text: dict[str, str],
) -> dict[str, Any]:
    """命中 / 已核 / skip 三态计数。deck thesis 只走 deck_facts 的既有读取。

    只判已经有画布可看的页；画布缺失的页不参与计数，免得把生成中的页混成 skip 噪声。
    计数口径：hit 按命中的断言条目计，checked/skipped 按页计；一个页可同时属多个 skip 原因，
    所以三个原因桶各自独立计数，`*_skipped_slides` 是它们的并集（每页只计一次）。
    """
    outline_text = artifact_text.get("outline.md")
    blueprint_items = _json_slide_items(artifact_text.get("blueprint.json"))
    visual_items = _json_slide_items(artifact_text.get("slide_visual_plan.json"))
    thesis = deck_facts.read_deck_thesis(outline_text) if outline_text is not None else ""

    records: list[dict[str, Any]] = []
    checked: list[int] = []
    skipped_missing_outline: list[int] = []
    skipped_unreadable_blueprint: list[int] = []
    skipped_page_without_claims: list[int] = []
    for slide_no in sorted(svg_text_by_slide):
        page_entries = _page_grounding_entries(blueprint_items, slide_no, "blueprint.json") + _page_grounding_entries(
            visual_items, slide_no, "slide_visual_plan.json"
        )
        if outline_text is None:
            skipped_missing_outline.append(slide_no)
        if blueprint_items is None:
            skipped_unreadable_blueprint.append(slide_no)
        if not page_entries:
            skipped_page_without_claims.append(slide_no)
        if outline_text is None or blueprint_items is None or not page_entries:
            # 依据缺失：skip 并单独计数，不得写成命中，也不得用默认值猜判。
            continue
        checked.append(slide_no)
        grounding_texts = ([thesis] if thesis else []) + [text for _source, text in page_entries]
        grounding_sources = ([_THESIS_GROUNDING_SOURCE] if thesis else []) + _dedupe_keep_order(
            [source for source, _text in page_entries]
        )
        records.extend(
            _ungrounded_completion_records(
                slide_no,
                svg_text_by_slide[slide_no],
                grounding_texts,
                grounding_sources,
                bool(thesis),
            )
        )

    total = len(records)
    # 命中页集合取自截断前的全量记录：记录列表有上限，页号集合不能有，否则文案里的页号会比
    # hits 少（第 2 轮复核 BLOCKING B-2）。
    hit_slides = sorted({int(item.get("slide_no") or 0) for item in records if int(item.get("slide_no") or 0) > 0})
    skipped = sorted(
        set(skipped_missing_outline) | set(skipped_unreadable_blueprint) | set(skipped_page_without_claims)
    )
    return {
        "ungrounded_completion_risks": records[:UNGROUNDED_COMPLETION_RISK_LIMIT],
        "ungrounded_completion_risk_total": total,
        "ungrounded_completion_risks_truncated": total > UNGROUNDED_COMPLETION_RISK_LIMIT,
        "ungrounded_completion_hit_slides": hit_slides,
        "ungrounded_completion_clause_char_limit": UNGROUNDED_COMPLETION_CLAUSE_CHAR_LIMIT,
        "ungrounded_completion_grounding_target_limit": UNGROUNDED_COMPLETION_GROUNDING_TARGET_LIMIT,
        "ungrounded_completion_checked_slides": sorted(set(checked)),
        "ungrounded_completion_skipped_slides": skipped,
        "ungrounded_completion_skipped_missing_outline_slides": sorted(set(skipped_missing_outline)),
        "ungrounded_completion_skipped_unreadable_blueprint_slides": sorted(set(skipped_unreadable_blueprint)),
        "ungrounded_completion_skipped_page_without_claims_slides": sorted(set(skipped_page_without_claims)),
    }


def _ungrounded_completion_reason(
    hit_slides: list[int],
    total: int,
    records_truncated: bool,
    checked: list[int],
    skipped: list[int],
) -> str:
    # 页号与 hits 同源于全量命中记录：记录列表的上限只裁剪发布出来的记录，不裁剪这里的页号，
    # 否则会出现「hits=26 却只列 12 页」这种自相矛盾的文案（第 2 轮复核 BLOCKING B-2）。
    truncation_note = (
        f"Hit records are capped at {UNGROUNDED_COMPLETION_RISK_LIMIT}: "
        f"{UNGROUNDED_COMPLETION_RISK_LIMIT} of {total} published, records_truncated=true "
        f"(the slide list above still covers every hit). "
        if records_truncated
        else ""
    )
    return (
        f"Ungrounded completion-state assertion on slide(s) {', '.join(str(item) for item in hit_slides)}: "
        f"hits={total} over checked_pages={len(checked)} skipped_pages={len(skipped)}. "
        + truncation_note
        + "Counting unit: hits are per matched assertion, checked/skipped are per page. "
        "Observability only; export eligibility is unchanged. Each hit record carries its canvas clause "
        "and the evidence-side candidates it was compared against."
    )


def collect_real_generation_risks(target: Path, status: dict[str, Any] | None = None) -> dict[str, Any]:
    status = status if isinstance(status, dict) else {}
    slide_entries = status.get("slides") if isinstance(status.get("slides"), list) else []
    slide_ids: list[int] = []
    for slide in slide_entries:
        if not isinstance(slide, dict):
            continue
        slide_no = int(slide.get("slide_no") or slide.get("slide_id") or 0)
        if slide_no > 0:
            slide_ids.append(slide_no)
    if not slide_ids:
        slide_ids = sorted(
            int(path.stem.split("_")[-1])
            for path in (target / "svg_output").glob("slide_*.svg")
            if path.stem.split("_")[-1].isdigit()
        )

    placeholder_slides: list[int] = []
    mojibake_risks: list[dict[str, Any]] = []
    artifact_text: dict[str, str] = {}
    svg_text_by_slide: dict[int, str] = {}

    def record_mojibake(path: Path, text: str) -> None:
        tokens = _find_mojibake_tokens(text)
        if not tokens:
            return
        rel = str(path.relative_to(target)).replace("\\", "/")
        mojibake_risks.append({"path": rel, "tokens": tokens[:6]})

    for rel in ("outline.md", "blueprint.json", "slide_visual_plan.json"):
        file_path = target / rel
        if not file_path.exists():
            continue
        try:
            content = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        artifact_text[rel] = content
        record_mojibake(file_path, content)

    for slide_id in slide_ids:
        svg_path = target / "svg_output" / f"slide_{slide_id:02d}.svg"
        if not svg_path.exists():
            continue
        try:
            svg_text = svg_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        svg_text_by_slide[slide_id] = svg_text
        if _is_placeholder_svg(svg_text):
            placeholder_slides.append(slide_id)
        record_mojibake(svg_path, svg_text)

    for risk in mojibake_risks:
        risk["tokens"] = _dedupe_keep_order([str(item) for item in risk.get("tokens") or []])[:6]
    return {
        "placeholder_slides": sorted({int(item) for item in placeholder_slides if int(item) > 0}),
        "mojibake_risks": mojibake_risks[:24],
        **_collect_ungrounded_completion_observation(svg_text_by_slide, artifact_text),
    }


def apply_real_generation_guards(target: Path, status: dict[str, Any], readiness: dict[str, Any]) -> dict[str, Any]:
    guarded = dict(readiness or {})
    risks = collect_real_generation_risks(target, status)
    placeholder_slides = risks.get("placeholder_slides") or []
    export_placeholder_slides = [
        int(item)
        for item in guarded.get("placeholder_slides") or []
        if isinstance(item, int) or str(item).isdigit()
    ]
    mojibake_risks = risks.get("mojibake_risks") or []
    completion_observation = {
        key: value for key, value in risks.items() if str(key).startswith("ungrounded_completion_")
    }
    completion_risks = completion_observation.get("ungrounded_completion_risks") or []
    completion_total = int(completion_observation.get("ungrounded_completion_risk_total") or 0)
    completion_hit_slides = completion_observation.get("ungrounded_completion_hit_slides") or []
    completion_truncated = bool(completion_observation.get("ungrounded_completion_risks_truncated"))
    completion_checked = completion_observation.get("ungrounded_completion_checked_slides") or []
    completion_skipped = completion_observation.get("ungrounded_completion_skipped_slides") or []
    reason_codes = [str(code) for code in guarded.get("reason_codes") or [] if str(code).strip()]
    reasons = [str(item) for item in guarded.get("reasons") or [] if str(item).strip()]

    if placeholder_slides:
        reason_codes.append("placeholder_detected")
        reasons.append(
            "Placeholder SVG detected. placeholder is dry-run only; regenerate real AI-authored content before export."
        )
    if mojibake_risks:
        reason_codes.append("mojibake_detected")
        reasons.append("Text integrity check failed: mojibake markers found in project artifacts.")
    if completion_risks:
        # Slice A 只观测：写进 reasons/计数，绝不参与下面的 blocked 判定。
        reason_codes.append(UNGROUNDED_COMPLETION_REASON_CODE)
        reasons.append(
            _ungrounded_completion_reason(
                completion_hit_slides,
                completion_total,
                completion_truncated,
                completion_checked,
                completion_skipped,
            )
        )

    blocked = bool(placeholder_slides or mojibake_risks)
    if blocked:
        guarded["ready"] = False
        guarded["status"] = "not_ready"
        guarded["real_generation_blocked"] = True
    guarded["reason_codes"] = _dedupe_keep_order(reason_codes)
    guarded["reasons"] = _dedupe_keep_order(reasons)
    guarded["placeholder_slides"] = placeholder_slides or export_placeholder_slides
    if placeholder_slides:
        guarded["detected_placeholder_slides"] = placeholder_slides
    guarded["mojibake_risks"] = mojibake_risks
    # 只写观测键（命中记录 + 计数/上限/skip 归因），不写 ready/status/blocked 中的任何一项。
    guarded.update(completion_observation)
    return guarded
