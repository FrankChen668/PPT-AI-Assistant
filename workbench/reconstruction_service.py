from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from workbench.generation_settings import GenerationConfig, load_generation_config
from workbench.provider_runtime import call_visual_generate, supports_visual_input

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_SCRIPTS = REPO_ROOT / "my-ppt-skill" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

from generate_executor_packet import build_executor_packet, generate_executor_packet  # noqa: E402
from pipeline.reconstruction_observations import (  # noqa: E402
    OBSERVATION_SCHEMA_VERSION,
    normalize_reconstruction_observations,
)


def visual_model_config() -> GenerationConfig:
    config = load_generation_config(provider_override="google")
    if not config.configured():
        raise ValueError("尚未配置 Gemini 视觉模型，无法解析图片或 PDF。")
    if not supports_visual_input(config):
        raise ValueError("当前 Gemini 模型未验证支持图片解析。")
    return config


def canvas_format_for_frame(width_px: int, height_px: int) -> str:
    if width_px <= 0 or height_px <= 0:
        raise ValueError("图片页面尺寸无效。")
    ratio = width_px / height_px
    candidates = _skill_canvas_specs()
    matches = [
        (abs(ratio - spec.width / spec.height) / (spec.width / spec.height), spec.key)
        for spec in candidates
        if abs(ratio - spec.width / spec.height) / (spec.width / spec.height) <= 0.01
    ]
    if not matches:
        raise ValueError("素材页面比例不匹配现有原生画布格式，无法在不变形的前提下复刻。")
    return min(matches, key=lambda item: item[0])[1]


def _skill_canvas_specs():
    from workbench.formal_planning import _skill_function

    return _skill_function("config_registry", "list_canvas_specs")()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def copy_visual_sources(project_path: Path, upload_root: Path, manifest: dict[str, Any], mode: str) -> dict[str, Any]:
    from workbench.reconstruction_uploads import read_visual_page

    records: list[dict[str, Any]] = []
    page_sources: dict[str, dict[str, Any]] = {}
    for page in manifest["pages"]:
        page_no = int(page["page_no"])
        source_id = f"visual-page-{page_no:02d}"
        body, verified = read_visual_page(str(manifest["upload_id"]), page_no, upload_root.parent.parent)
        if verified["source_hash"] != page["source_hash"]:
            raise ValueError("上传页面完整性校验失败。")
        relative = f"sources/{source_id}.png"
        source_path = (project_path / relative).resolve()
        if project_path.resolve() not in source_path.parents:
            raise ValueError("复刻素材路径无效。")
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_bytes(body)
        records.append({
            "source_id": source_id,
            "source_type": "visual_reference",
            "reference_only": True,
            "status": "ready",
            "original": relative,
            "sha256": verified["source_hash"],
            "frame": {"width_px": int(verified["width_px"]), "height_px": int(verified["height_px"])},
        })
        page_sources[str(page_no)] = {
            "slide_id": page_no,
            "source_id": source_id,
            "relative_path": relative,
            "source_hash": verified["source_hash"],
            "width_px": int(verified["width_px"]),
            "height_px": int(verified["height_px"]),
            "asset_regions": page.get("asset_regions") if isinstance(page.get("asset_regions"), list) else [],
        }
    _write_json(project_path / "source_manifest.json", {"schema_version": "source-manifest-v1", "records": records})
    _write_json(project_path / "sources" / "manifest.json", {
        "schema_version": 1,
        "project": project_path.name,
        "records": [
            {"id": record["source_id"], "type": record["source_type"], "original": record["original"]}
            for record in records
        ],
    })
    _write_json(project_path / "reconstruction_sources.json", {"mode": mode, "slides": page_sources})
    plan_path = project_path / "slide_visual_plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    for slide in plan.get("slides", []):
        if not isinstance(slide, dict):
            continue
        page = page_sources.get(str(slide.get("slide_id")))
        if not page:
            continue
        width = page["width_px"]
        height = page["height_px"]
        objects: list[dict[str, Any]] = [{
            "id": "source-frame",
            "kind": "unknown",
            "confidence": "high",
            "isolation_status": "not_applicable",
            "provenance": "deterministic_measurement",
            "bbox_px": [0, 0, width, height],
        }]
        for index, region in enumerate(page["asset_regions"], start=1):
            if not isinstance(region, list) or len(region) != 4:
                continue
            objects.append({
                "id": f"source-asset-{index}",
                "kind": "asset",
                "confidence": "high",
                "isolation_status": "isolated",
                "provenance": "deterministic_measurement",
                "bbox_px": region,
                "route": "source_faithful_asset",
            })
        slide["source_observations"] = {
            "schema_version": OBSERVATION_SCHEMA_VERSION,
            "source_id": page["source_id"],
            "frame_mapping": "full_frame",
            "source_sha256": page["source_hash"],
            "source_frame": {"width_px": width, "height_px": height},
            "objects": objects,
        }
    _write_json(plan_path, plan)
    for slide in plan.get("slides", []):
        if isinstance(slide, dict) and slide.get("source_observations"):
            generate_executor_packet(project_path, slide_id=int(slide.get("slide_id") or 0))
    return {"mode": mode, "slides": page_sources, "page_count": len(page_sources)}


def _json_response(text: str) -> dict[str, Any]:
    candidate = str(text or "").strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.I)
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ValueError("视觉模型返回格式无法解析；本页保留原始素材，可单页重试。") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("svg"), str) or not isinstance(payload.get("observations"), list):
        raise ValueError("视觉模型未返回 SVG 与观测列表；本页保留原始素材，可单页重试。")
    if len(payload["svg"].encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("视觉模型生成内容超过单页安全上限。")
    return payload


def _clean_model_observations(values: list[Any]) -> list[dict[str, Any]]:
    allowed = {
        "kind", "confidence", "isolation_status", "bbox_px", "endpoints_px", "text_verbatim", "font_size_px",
        "line_count_observed", "anchor", "parent", "peer_family",
    }
    result = []
    for index, value in enumerate(values[:128], start=1):
        if not isinstance(value, dict):
            raise ValueError(f"视觉模型观测第 {index} 项格式无效。")
        item = {key: value[key] for key in allowed if key in value}
        if item.get("kind") == "text":
            font_size = item.get("font_size_px")
            if (
                isinstance(font_size, bool)
                or not isinstance(font_size, (int, float))
                or not math.isfinite(float(font_size))
                or font_size <= 0
            ):
                raise ValueError(f"视觉模型文字观测第 {index} 项缺少有效 font_size_px。")
        item["id"] = f"model-observation-{index:03d}"
        item["provenance"] = "model_observation"
        result.append(item)
    return result


def _check_svg_reconstruction_frame(root: ET.Element, observations: dict[str, Any]) -> None:
    frame = observations.get("target_frame")
    if not isinstance(frame, dict):
        raise ValueError("复刻 packet 缺少归一化目标画布。")
    width, height = frame.get("width"), frame.get("height")
    if (
        isinstance(width, bool) or not isinstance(width, (int, float))
        or isinstance(height, bool) or not isinstance(height, (int, float))
        or width <= 0 or height <= 0
    ):
        raise ValueError("复刻 packet 目标画布尺寸无效。")

    def number(raw: str | None, name: str, default: float | None = None) -> float:
        if raw is None and default is not None:
            return default
        try:
            result = float(str(raw).strip().removesuffix("px"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"复刻 SVG {name} 必须使用目标画布像素数值。") from exc
        if not math.isfinite(result):
            raise ValueError(f"复刻 SVG {name} 必须是有限数值。")
        return result

    if not math.isclose(number(root.get("width"), "width"), width, abs_tol=0.01) or not math.isclose(
        number(root.get("height"), "height"), height, abs_tol=0.01
    ):
        raise ValueError(f"复刻 SVG 画布必须为 {width:g}×{height:g} 目标坐标。")
    view_box = [number(part, "viewBox") for part in re.split(r"[\s,]+", root.get("viewBox", "").strip()) if part]
    if len(view_box) != 4 or any(
        not math.isclose(actual, expected, abs_tol=0.01)
        for actual, expected in zip(view_box, (0.0, 0.0, float(width), float(height)))
    ):
        raise ValueError("复刻 SVG viewBox 必须与归一化目标画布完全一致。")

    x_attributes = {"x", "x1", "x2", "cx"}
    y_attributes = {"y", "y1", "y2", "cy"}

    def check_bounds(left: float, top: float, right: float, bottom: float, tag: str) -> None:
        if left < -0.01 or top < -0.01:
            raise ValueError(f"复刻 SVG {tag} 超出目标画布左侧或顶部。")
        if right > width + 0.01:
            raise ValueError(f"shape-outside-right: {tag} extends to x={right:.1f}, beyond canvas width {width:g}.")
        if bottom > height + 0.01:
            raise ValueError(f"shape-outside-bottom: {tag} extends to y={bottom:.1f}, beyond canvas height {height:g}.")

    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if node.get("transform"):
            raise ValueError("复刻 SVG 禁止 transform；请直接使用归一化目标坐标。")
        if node.get("style") is not None or node.get("class") is not None:
            raise ValueError("复刻 SVG 不得通过 CSS 或 class 间接控制坐标与字号。")
        for name in x_attributes.intersection(node.attrib):
            coordinate = number(node.get(name), name)
            if coordinate < 0 or coordinate > width:
                raise ValueError(f"复刻 SVG x 坐标 {coordinate:g} 超出目标画布宽度 {width:g}。")
        for name in y_attributes.intersection(node.attrib):
            coordinate = number(node.get(name), name)
            if coordinate < 0 or coordinate > height:
                raise ValueError(f"复刻 SVG y 坐标 {coordinate:g} 超出目标画布高度 {height:g}。")
        if tag in {"rect", "image"}:
            x, y = number(node.get("x"), "x", 0), number(node.get("y"), "y", 0)
            w, h = number(node.get("width"), "width", 0), number(node.get("height"), "height", 0)
            if w < 0 or h < 0:
                raise ValueError("复刻 SVG 形状宽高不得为负数。")
            check_bounds(x, y, x + w, y + h, tag)
        elif tag == "circle":
            cx, cy, radius = number(node.get("cx"), "cx"), number(node.get("cy"), "cy"), number(node.get("r"), "r")
            check_bounds(cx - radius, cy - radius, cx + radius, cy + radius, tag)
        elif tag == "ellipse":
            cx, cy = number(node.get("cx"), "cx"), number(node.get("cy"), "cy")
            rx, ry = number(node.get("rx"), "rx"), number(node.get("ry"), "ry")
            check_bounds(cx - rx, cy - ry, cx + rx, cy + ry, tag)
        elif tag in {"polygon", "polyline"}:
            coordinates = [number(part, "points") for part in re.split(r"[\s,]+", node.get("points", "").strip()) if part]
            if len(coordinates) < 2 or len(coordinates) % 2:
                raise ValueError(f"复刻 SVG {tag} points 格式无效。")
            xs, ys = coordinates[::2], coordinates[1::2]
            check_bounds(min(xs), min(ys), max(xs), max(ys), tag)
        if tag in {"text", "tspan"} and node.get("font-size") is not None:
            font_size = number(node.get("font-size"), "font-size")
            if font_size <= 0 or font_size > height:
                raise ValueError("复刻 SVG font-size 必须使用归一化目标画布字号。")

    text_nodes = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "text"]
    unmatched = list(text_nodes)
    for item in observations.get("objects", []):
        if not isinstance(item, dict) or item.get("kind") != "text" or item.get("font_size_target") is None:
            continue
        text = str(item.get("text_verbatim") or "")
        compact_text = re.sub(r"\s+", "", text)
        match = next((node for node in unmatched if "".join(node.itertext()) == text), None)
        if match is None and compact_text:
            match = next(
                (node for node in unmatched if re.sub(r"\s+", "", "".join(node.itertext())) == compact_text),
                None,
            )
        if match is None:
            raise ValueError(f"复刻 SVG 缺少观测文字或文字不一致：{text[:32]}")
        unmatched.remove(match)
        actual_size = number(match.get("font-size"), "font-size")
        if not math.isclose(actual_size, float(item["font_size_target"]), abs_tol=0.5):
            raise ValueError(
                f"复刻 SVG 字号未按源图比例缩放：实际 {actual_size:g}px，目标 {float(item['font_size_target']):g}px。"
            )


def _check_svg_assets(svg: str, packet: dict[str, Any]) -> None:
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError("视觉模型返回的 SVG XML 无效。") from exc
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("视觉模型返回内容不是 SVG。")
    observations = packet.get("reconstruction_observations")
    if isinstance(observations, dict):
        _check_svg_reconstruction_frame(root, observations)
    assets = packet.get("reconstruction_assets")
    routes = assets.get("assets", []) if isinstance(assets, dict) else []
    expected = {str(item.get("crop_path") or "") for item in routes if isinstance(item, dict)}
    actual: set[str] = set()
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "image":
            continue
        href = str(node.get("href") or node.get("{http://www.w3.org/1999/xlink}href") or "")
        if href not in expected:
            raise ValueError("复刻 SVG 只能引用已受控生成的局部素材裁图，不能嵌入整页图或外部图片。")
        actual.add(href)
    if expected != actual:
        raise ValueError("视觉模型未按要求放置全部局部素材裁图；本页未通过校验。")


def generate_visual_slide(project_name: str, project_path: Path, slide_id: int, mode: str, image_bytes: bytes, config: GenerationConfig) -> dict[str, Any]:
    from workbench.generation import auto_generate_slide

    source_doc = json.loads((project_path / "reconstruction_sources.json").read_text(encoding="utf-8"))
    slide_source = source_doc.get("slides", {}).get(str(slide_id))
    if not isinstance(slide_source, dict):
        raise ValueError("本页原始素材引用不存在。")
    source_path = (project_path / slide_source["relative_path"]).resolve()
    if project_path.resolve() not in source_path.parents or not source_path.is_file():
        raise ValueError("本页原始素材文件缺失。")
    if hashlib.sha256(source_path.read_bytes()).hexdigest() != slide_source.get("source_hash"):
        raise ValueError("本页原始素材完整性校验失败。")
    plan_path = project_path / "slide_visual_plan.json"
    page = slide_source
    page_no = int(slide_id)
    slide_mode = mode if mode in {"auto", "editable_first", "fidelity_first"} else str(source_doc.get("mode") or "auto")
    mode_instruction = {
        "auto": "在编辑能力与原图还原之间自行平衡。",
        "editable_first": "优先使用原生矢量形状和可编辑文字，只有确定性局部素材裁图可用位图。",
        "fidelity_first": "优先保留原图的层级、间距、配色和局部视觉资产，同时保持文字与基本图形可编辑。",
    }[slide_mode]
    response_box: dict[str, Any] = {}

    def generate(prompt: str, _config: GenerationConfig) -> str:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        plan_slide = next((item for item in plan.get("slides", []) if isinstance(item, dict) and int(item.get("slide_id") or 0) == page_no), None)
        if not isinstance(plan_slide, dict):
            raise ValueError("本页复刻计划不存在。")
        raw_obs = plan_slide.get("source_observations")
        if not isinstance(raw_obs, dict):
            raise ValueError("本页缺少来源观测基线。")
        packet = build_executor_packet(project_path, slide_id=page_no)
        reconstruction = packet.get("reconstruction_observations")
        if not isinstance(reconstruction, dict):
            raise ValueError("本页缺少可归一化的复刻目标坐标。")
        target_frame = reconstruction["target_frame"]
        scale = reconstruction["scale"]
        prompt = f"""{prompt}

## 图片复刻输出约束
- 复刻模式：{mode_instruction}
- SVG 的唯一坐标系是目标画布 {target_frame['width']}×{target_frame['height']}；根节点必须写出匹配的 width、height 与 viewBox。
- 观察坐标按比例 {scale['x']}×{scale['y']} 归一化；源图像素只用于观察，SVG 的 x/y/宽高/字号必须直接使用目标画布像素，不能把 2x 源坐标写入 SVG。
- 使用 `bbox_target` 和 `endpoints_target` 布局；`bbox_source_px`、`endpoints_source_px` 仅作证据。字号使用目标坐标；观测返回源图字号 `font_size_px`，SVG 字号必须等于它乘以统一缩放比例。
- 直接写最终坐标，禁止 transform；文字必须是可编辑 <text>，严格照录可见文字，不插入字符间空格或额外字距。图形优先原生 SVG 形状；禁止整页截图、data URI、外部图片、CSS、class、mask 与 rgba。
- 如果 Executor Packet 指定了受控局部裁图，只能用该 packet 给出的 crop_path 和 bbox_target，且必须全部使用。
- 另返回观测列表，bbox_px 使用源图像素；每条 text 观测必须含 font_size_px、原文和 line_count_observed。观测仅供复核，不得伪造人工核验来源。
- 仅返回 JSON 对象：{{"svg":"完整 SVG 字符串","observations":[{{"kind":"text|shape|connector|unknown","confidence":"high|medium|low","isolation_status":"isolated|ambiguous|not_applicable","bbox_px":[x,y,w,h],"text_verbatim":"原文","font_size_px":48,"line_count_observed":1}}]}}。没有文字的对象可省略文字字段。

服务端权威源帧：{json.dumps(raw_obs['source_frame'], separators=(',', ':'))}
服务端归一化目标帧：{json.dumps(target_frame, separators=(',', ':'))}
"""
        response = call_visual_generate(prompt, config, image_bytes, "image/png")
        parsed = _json_response(response)
        model_observations = _clean_model_observations(parsed["observations"])
        updated_source_observations = dict(raw_obs)
        updated_source_observations["objects"] = [
            *[item for item in raw_obs["objects"] if str(item.get("id", "")).startswith("source-")],
            *model_observations,
        ]
        updated_source_observations["source_frame"] = {
            "width_px": page["width_px"], "height_px": page["height_px"]
        }
        updated_source_observations["source_sha256"] = page["source_hash"]
        updated_source_observations["source_id"] = page["source_id"]
        blueprint = json.loads((project_path / "blueprint.json").read_text(encoding="utf-8"))
        blueprint_slide = next(
            item for item in blueprint.get("slides", [])
            if isinstance(item, dict) and int(item.get("id") or 0) == page_no
        )
        normalized = normalize_reconstruction_observations(
            project_path,
            blueprint_slide=blueprint_slide,
            plan_slide={**plan_slide, "source_observations": updated_source_observations},
            canvas_key=str(packet["design_spec_summary"]["canvas"]),
        )
        if not isinstance(normalized, dict):
            raise ValueError("本页复刻观测无法归一化到目标画布。")
        packet["reconstruction_observations"] = normalized
        _check_svg_assets(parsed["svg"], packet)
        plan_slide["source_observations"] = updated_source_observations
        _write_json(plan_path, plan)
        generate_executor_packet(project_path, slide_id=page_no)
        response_box.update({"packet": packet, "observation_count": len(parsed["observations"])})
        return parsed["svg"]

    result = auto_generate_slide(
        project_name,
        project_path,
        int(slide_id),
        config=config,
        generate=generate,
        polish_effort="fast",
        _runtime_component="component.workbench.visual-reconstruction",
        max_generation_attempts=1,
    )
    status_path = project_path / "workbench_status.json"
    status = json.loads(status_path.read_text(encoding="utf-8"))
    slide = next((item for item in status.get("slides", []) if int(item.get("slide_id") or 0) == int(slide_id)), None)
    if isinstance(slide, dict):
        slide["reconstruction_status"] = "generated"
        slide["reconstruction_observation_count"] = response_box.get("observation_count", 0)
    status_path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**result, "observation_count": response_box.get("observation_count", 0)}
