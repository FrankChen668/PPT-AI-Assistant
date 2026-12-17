"""Validate and normalize reconstruction source observations for the existing Executor path."""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from PIL import Image

from ppt_ai_core_standards import get_canvas_spec


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    return payload if isinstance(payload, dict) else {}


OBSERVATION_SCHEMA_VERSION = "reconstruction-observations-v1"
VALID_OBSERVATION_KINDS = {"text", "shape", "connector", "asset", "unknown"}
VALID_OBSERVATION_CONFIDENCE = {"high", "medium", "low"}
VALID_ISOLATION_STATUS = {"isolated", "ambiguous", "not_applicable"}
VERIFIED_BINDING_PROVENANCE = {"deterministic_measurement", "manual_verified"}
ROUTE_SOURCE_FAITHFUL_ASSET = "source_faithful_asset"


def _resolve_visual_reference_path(project_dir: Path, original: str) -> Path:
    raw = Path(original)
    candidates = [raw] if raw.is_absolute() else [project_dir / raw, project_dir / "sources" / raw]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    raise ValueError(f"source_observations visual reference is missing: {original}")


def resolve_visual_reference(project_dir: Path, source_id: str) -> tuple[Path, bytes, dict[str, Any]]:
    """Return the pinned visual reference file, its verified bytes and its identity record.

    This is the single place a source reference's identity is established, so anything that cuts
    pixels out of it goes through the same sha256 and frame verification instead of re-deciding.
    """
    manifest = _load_json(project_dir / "source_manifest.json")
    records = manifest.get("records")
    if not isinstance(records, list):
        raise ValueError("source_observations require source_manifest.json records")
    record = next(
        (
            item
            for item in records
            if isinstance(item, dict) and str(item.get("source_id") or "") == source_id
        ),
        None,
    )
    if not isinstance(record, dict):
        raise ValueError(f"source_observations source_id not found in source_manifest.json: {source_id}")
    if record.get("source_type") != "visual_reference" or record.get("reference_only") is not True:
        raise ValueError(f"source_observations source_id is not a visual_reference: {source_id}")
    if str(record.get("status") or "") in {"missing_source", "empty_source", "invalid_source"}:
        raise ValueError(f"source_observations visual reference is invalid: {source_id}")

    expected_sha = str(record.get("sha256") or "").strip().lower()
    if len(expected_sha) != 64:
        raise ValueError(f"source_observations visual reference has no stable sha256: {source_id}")

    source_path = _resolve_visual_reference_path(project_dir, str(record.get("original") or ""))
    body = source_path.read_bytes()
    actual_sha = hashlib.sha256(body).hexdigest()
    if actual_sha != expected_sha:
        raise ValueError(
            f"source_observations visual reference sha256 drifted for {source_id}: "
            f"manifest={expected_sha} actual={actual_sha}"
        )
    try:
        with Image.open(source_path) as image:
            width_px, height_px = image.size
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"source_observations visual reference cannot be opened: {source_id}") from exc

    manifest_frame = record.get("frame")
    if isinstance(manifest_frame, dict):
        manifest_width = manifest_frame.get("width_px")
        manifest_height = manifest_frame.get("height_px")
        if manifest_width != width_px or manifest_height != height_px:
            raise ValueError(
                f"source_observations visual reference frame drifted for {source_id}: "
                f"manifest={manifest_width}x{manifest_height} actual={width_px}x{height_px}"
            )

    identity = {
        "source_id": source_id,
        "sha256": actual_sha,
        "width_px": int(width_px),
        "height_px": int(height_px),
    }
    return source_path, body, identity


def _visual_reference_identity(project_dir: Path, source_id: str) -> dict[str, Any]:
    return resolve_visual_reference(project_dir, source_id)[2]


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _normalize_bbox(value: Any, *, width: int, height: int, path: str) -> list[float] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{path} must be [x, y, w, h]")
    numbers = [_finite_number(item) for item in value]
    if any(item is None for item in numbers):
        raise ValueError(f"{path} must contain finite numbers")
    x, y, box_width, box_height = [float(item) for item in numbers if item is not None]
    if x < 0 or y < 0 or box_width <= 0 or box_height <= 0:
        raise ValueError(f"{path} must have non-negative origin and positive size")
    if x + box_width > width + 1e-6 or y + box_height > height + 1e-6:
        raise ValueError(f"{path} exceeds source frame")
    return [x, y, box_width, box_height]


def _normalize_endpoints(value: Any, *, width: int, height: int, path: str) -> list[list[float]] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{path} must contain exactly two points")
    result: list[list[float]] = []
    for index, point in enumerate(value):
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError(f"{path}[{index}] must be [x, y]")
        x = _finite_number(point[0])
        y = _finite_number(point[1])
        if x is None or y is None:
            raise ValueError(f"{path}[{index}] must contain finite numbers")
        if x < 0 or y < 0 or x > width + 1e-6 or y > height + 1e-6:
            raise ValueError(f"{path}[{index}] exceeds source frame")
        result.append([x, y])
    return result


def _scale_bbox(box: list[float], *, scale_x: float, scale_y: float) -> list[float]:
    return [
        round(box[0] * scale_x, 3),
        round(box[1] * scale_y, 3),
        round(box[2] * scale_x, 3),
        round(box[3] * scale_y, 3),
    ]


def _scale_points(points: list[list[float]], *, scale_x: float, scale_y: float) -> list[list[float]]:
    return [[round(point[0] * scale_x, 3), round(point[1] * scale_y, 3)] for point in points]


def normalize_reconstruction_observations(
    project_dir: Path,
    *,
    blueprint_slide: dict[str, Any],
    plan_slide: dict[str, Any],
    canvas_key: str,
) -> dict[str, Any] | None:
    raw = plan_slide.get("source_observations")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("source_observations must be an object")
    if raw.get("schema_version") != OBSERVATION_SCHEMA_VERSION:
        raise ValueError(f"source_observations schema_version must be {OBSERVATION_SCHEMA_VERSION}")
    if raw.get("frame_mapping") != "full_frame":
        raise ValueError("source_observations frame_mapping must be full_frame in v1")

    source_id = str(raw.get("source_id") or "").strip()
    if not source_id:
        raise ValueError("source_observations source_id is required")
    source_refs = blueprint_slide.get("source_refs")
    if not isinstance(source_refs, list) or source_id not in {str(item) for item in source_refs}:
        raise ValueError(
            f"source_observations source_id must be referenced by the target blueprint slide: {source_id}"
        )

    identity = _visual_reference_identity(project_dir, source_id)
    raw_sha = str(raw.get("source_sha256") or "").strip().lower()
    if raw_sha != identity["sha256"]:
        raise ValueError(
            f"source_observations source_sha256 mismatch for {source_id}: "
            f"observed={raw_sha or 'missing'} actual={identity['sha256']}"
        )

    frame = raw.get("source_frame")
    if not isinstance(frame, dict):
        raise ValueError("source_observations source_frame is required")
    width_px = frame.get("width_px")
    height_px = frame.get("height_px")
    if width_px != identity["width_px"] or height_px != identity["height_px"]:
        raise ValueError(
            f"source_observations source_frame mismatch for {source_id}: "
            f"observed={width_px}x{height_px} actual={identity['width_px']}x{identity['height_px']}"
        )

    objects = raw.get("objects")
    if not isinstance(objects, list) or not objects:
        raise ValueError("source_observations objects must be a non-empty list")

    raw_ids: list[str] = []
    for index, item in enumerate(objects):
        if not isinstance(item, dict):
            raise ValueError(f"source_observations objects[{index}] must be an object")
        object_id = str(item.get("id") or "").strip()
        if not object_id:
            raise ValueError(f"source_observations objects[{index}].id is required")
        raw_ids.append(object_id)
    if len(raw_ids) != len(set(raw_ids)):
        raise ValueError("source_observations object ids must be unique")

    canvas = get_canvas_spec(canvas_key)
    source_ratio = identity["width_px"] / identity["height_px"]
    target_ratio = canvas.width / canvas.height
    if abs(source_ratio - target_ratio) / target_ratio > 0.01:
        raise ValueError(
            "source_observations full_frame aspect ratio does not match target canvas; "
            "use a future explicit mapping mode instead of distorting source geometry"
        )
    scale_x = canvas.width / identity["width_px"]
    scale_y = canvas.height / identity["height_px"]
    object_ids = set(raw_ids)
    normalized_objects: list[dict[str, Any]] = []
    binding_count = 0

    for index, item in enumerate(objects):
        object_id = raw_ids[index]
        path = f"source_observations objects[{index}]"
        kind = str(item.get("kind") or "").strip()
        if kind not in VALID_OBSERVATION_KINDS:
            raise ValueError(f"{path}.kind must be one of {sorted(VALID_OBSERVATION_KINDS)}")
        confidence = str(item.get("confidence") or "").strip()
        if confidence not in VALID_OBSERVATION_CONFIDENCE:
            raise ValueError(f"{path}.confidence must be one of {sorted(VALID_OBSERVATION_CONFIDENCE)}")
        isolation_status = str(item.get("isolation_status") or "").strip()
        if isolation_status not in VALID_ISOLATION_STATUS:
            raise ValueError(f"{path}.isolation_status must be one of {sorted(VALID_ISOLATION_STATUS)}")
        provenance = str(item.get("provenance") or "").strip()
        if not provenance:
            raise ValueError(f"{path}.provenance is required")

        bbox = _normalize_bbox(
            item.get("bbox_px"),
            width=identity["width_px"],
            height=identity["height_px"],
            path=f"{path}.bbox_px",
        )
        endpoints = _normalize_endpoints(
            item.get("endpoints_px"),
            width=identity["width_px"],
            height=identity["height_px"],
            path=f"{path}.endpoints_px",
        )
        if bbox is None and endpoints is None:
            raise ValueError(f"{path} requires bbox_px or endpoints_px")

        normalized: dict[str, Any] = {
            "id": object_id,
            "kind": kind,
            "confidence": confidence,
            "isolation_status": isolation_status,
            "provenance": provenance,
        }
        if bbox is not None:
            normalized["bbox_source_px"] = bbox
            normalized["bbox_target"] = _scale_bbox(bbox, scale_x=scale_x, scale_y=scale_y)
        if endpoints is not None:
            normalized["endpoints_source_px"] = endpoints
            normalized["endpoints_target"] = _scale_points(endpoints, scale_x=scale_x, scale_y=scale_y)

        if "font_size_px" in item:
            font_size = _finite_number(item.get("font_size_px"))
            if font_size is None or font_size <= 0:
                raise ValueError(f"{path}.font_size_px must be a positive finite number")
            normalized["font_size_source_px"] = font_size
            normalized["font_size_target"] = round(font_size * (scale_x + scale_y) / 2, 3)

        if kind == "text":
            text_verbatim = str(item.get("text_verbatim") or "")
            line_count = item.get("line_count_observed")
            if not text_verbatim:
                raise ValueError(f"{path}.text_verbatim is required for text observations")
            if not isinstance(line_count, int) or isinstance(line_count, bool) or line_count <= 0:
                raise ValueError(f"{path}.line_count_observed must be a positive integer")
            normalized["text_verbatim"] = text_verbatim
            normalized["line_count_observed"] = line_count

        anchor_value = item.get("anchor")
        if anchor_value is not None:
            if not isinstance(anchor_value, dict):
                raise ValueError(f"{path}.anchor must be an object")
            target_id = str(anchor_value.get("target_id") or "").strip()
            relation = str(anchor_value.get("relation") or "").strip()
            if not target_id or not relation:
                raise ValueError(f"{path}.anchor requires target_id and relation")
            if target_id != "source_frame" and target_id not in object_ids:
                raise ValueError(f"{path}.anchor target_id is unknown: {target_id}")
            if target_id == object_id:
                raise ValueError(f"{path}.anchor cannot target itself")
            anchor_out: dict[str, Any] = {"target_id": target_id, "relation": relation}
            offset = anchor_value.get("offset_px")
            if offset is not None:
                if not isinstance(offset, list) or len(offset) != 2:
                    raise ValueError(f"{path}.anchor.offset_px must be [dx, dy]")
                dx = _finite_number(offset[0])
                dy = _finite_number(offset[1])
                if dx is None or dy is None:
                    raise ValueError(f"{path}.anchor.offset_px must contain finite numbers")
                anchor_out["offset_source_px"] = [dx, dy]
                anchor_out["offset_target"] = [round(dx * scale_x, 3), round(dy * scale_y, 3)]
            normalized["anchor"] = anchor_out

        for optional_key in ("parent", "peer_family"):
            value = item.get(optional_key)
            if isinstance(value, str) and value.strip():
                clean_value = value.strip()
                if optional_key == "parent" and clean_value != "source_frame" and clean_value not in object_ids:
                    raise ValueError(f"{path}.parent is unknown: {clean_value}")
                normalized[optional_key] = clean_value

        unresolved: list[str] = []
        if confidence != "high":
            unresolved.append("confidence_not_high")
        if isolation_status not in {"isolated", "not_applicable"}:
            unresolved.append("measurement_not_isolated")
        if kind == "unknown":
            unresolved.append("kind_unresolved")
        if provenance not in VERIFIED_BINDING_PROVENANCE:
            unresolved.append("provenance_not_verified")
        if unresolved:
            normalized["binding"] = "advisory"
            normalized["unresolved_reasons"] = unresolved
        else:
            normalized["binding"] = "binding"
            binding_count += 1

        route_value = item.get("route")
        if route_value is not None:
            route = str(route_value or "").strip()
            if route != ROUTE_SOURCE_FAITHFUL_ASSET:
                raise ValueError(f"{path}.route must be {ROUTE_SOURCE_FAITHFUL_ASSET!r}, got {route_value!r}")
            if normalized["binding"] != "binding":
                raise ValueError(
                    f"{path}.route is only valid on a binding observation, "
                    f"unresolved={normalized.get('unresolved_reasons')}"
                )
            if kind != "asset":
                raise ValueError(f"{path}.route is only valid on an asset observation, got kind={kind!r}")
            if bbox is None:
                raise ValueError(f"{path}.route requires bbox_px to crop from")
            normalized["route"] = route

        normalized_objects.append(normalized)

    return {
        "schema_version": OBSERVATION_SCHEMA_VERSION,
        "source_id": source_id,
        "source_sha256": identity["sha256"],
        "frame_mapping": "full_frame",
        "source_frame": {"width_px": identity["width_px"], "height_px": identity["height_px"]},
        "target_frame": {"canvas": canvas.key, "width": canvas.width, "height": canvas.height},
        "scale": {"x": round(scale_x, 8), "y": round(scale_y, 8)},
        "precedence": "source_truth_over_generic_generation_heuristics",
        "summary": {
            "object_count": len(normalized_objects),
            "binding_count": binding_count,
            "advisory_count": len(normalized_objects) - binding_count,
        },
        "objects": normalized_objects,
    }


TYPOGRAPHY_OBSERVATION_ATTRIBUTE = "data-source-observation-id"


def _local_name(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _project_canvas_key(project_dir: Path) -> str:
    path = project_dir / "design_spec.md"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if stripped.startswith("- canvas:"):
            return stripped.split(":", 1)[1].strip().strip('"')
    return ""


def _slide_by_id(items: Any, slide_id: int, id_key: str) -> dict[str, Any]:
    if not isinstance(items, list):
        return {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            if int(item.get(id_key) or 0) == slide_id:
                return item
        except (TypeError, ValueError):
            continue
    return {}


def _font_size_for_fit(
    current_size: float, candidate_size: tuple[float, float], source_size: tuple[float, float]
) -> float:
    """P2's deterministic least-squares font-size fit; only the measurements come from this SVG."""
    width, height = candidate_size
    target_width, target_height = source_size
    denominator = width * width + height * height
    if min(width, height, target_width, target_height, current_size) <= 0 or denominator == 0:
        raise ValueError("font-size fitting requires positive source and candidate dimensions")
    scale = (width * target_width + height * target_height) / denominator
    return round(current_size * scale, 4)


def _validate_font_size_only(before: ET.Element, after: ET.Element, allowed_indices: set[int]) -> None:
    """Keep text, anchors, structure, and every non-authorized attribute unchanged."""
    before_elements = [node for node in before.iter() if isinstance(node.tag, str)]
    after_elements = [node for node in after.iter() if isinstance(node.tag, str)]
    if len(before_elements) != len(after_elements):
        raise ValueError("reconstruction typography changed SVG element structure")
    for index, (old, new) in enumerate(zip(before_elements, after_elements)):
        if old.tag != new.tag or old.text != new.text or old.tail != new.tail:
            raise ValueError(f"reconstruction typography changed SVG content at element {index}")
        changed = {
            key for key in old.attrib.keys() | new.attrib.keys() if old.get(key) != new.get(key)
        }
        unauthorized = changed - ({"font-size"} if index in allowed_indices else set())
        if unauthorized:
            raise ValueError(
                f"reconstruction typography changed protected SVG attributes at element {index}: "
                f"{sorted(unauthorized)}"
            )
        if "font-size" in changed:
            try:
                size = float(new.get("font-size", ""))
            except ValueError as exc:
                raise ValueError(f"reconstruction typography wrote invalid font-size at element {index}") from exc
            if not math.isfinite(size) or size <= 0:
                raise ValueError(f"reconstruction typography wrote non-positive font-size at element {index}")


def _text_font_targets(node: ET.Element) -> tuple[list[ET.Element], float] | None:
    text_nodes = [child for child in node.iter() if _local_name(child.tag) in {"text", "tspan"}]
    if any(
        re.search(r"(?:^|;)\s*font-size\s*:", child.get("style", ""), flags=re.IGNORECASE)
        or child.get("textLength") is not None
        or child.get("lengthAdjust") is not None
        for child in text_nodes
    ):
        return None
    font_nodes = [child for child in text_nodes if child.get("font-size") is not None]
    if not font_nodes:
        return None
    try:
        sizes = [float(child.get("font-size", "")) for child in font_nodes]
    except ValueError:
        return None
    if any(not math.isfinite(size) or size <= 0 for size in sizes):
        return None
    if any(not math.isclose(size, sizes[0], rel_tol=0, abs_tol=1e-6) for size in sizes[1:]):
        return None
    return font_nodes, sizes[0]


def _fit_svg_from_observations(svg_path: Path, observations: dict[str, Any]) -> list[dict[str, Any]]:
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    tree = ET.parse(svg_path, parser=parser)
    root = tree.getroot()
    if _local_name(root.tag) != "svg":
        return []
    try:
        view_box = [float(value) for value in re.split(r"[\s,]+", root.get("viewBox", "").strip()) if value]
    except ValueError:
        return []
    target_frame = observations.get("target_frame", {})
    canvas_width = float(target_frame.get("width") or 0)
    canvas_height = float(target_frame.get("height") or 0)
    if (
        len(view_box) != 4
        or not math.isclose(view_box[0], 0, rel_tol=0, abs_tol=1e-3)
        or not math.isclose(view_box[1], 0, rel_tol=0, abs_tol=1e-3)
        or canvas_width <= 0
        or canvas_height <= 0
        or not math.isclose(view_box[2], canvas_width, rel_tol=0, abs_tol=1e-3)
        or not math.isclose(view_box[3], canvas_height, rel_tol=0, abs_tol=1e-3)
    ):
        return []

    all_nodes = [node for node in root.iter() if isinstance(node.tag, str)]
    from export import raster

    candidates: list[tuple[str, ET.Element, list[ET.Element], float, tuple[float, float]]] = []
    skipped: list[dict[str, Any]] = []
    output_width = raster.PIXEL_W
    output_height = raster.PIXEL_H
    for observation in observations.get("objects", []):
        if observation.get("kind") != "text" or observation.get("binding") != "binding":
            continue
        observation_id = str(observation.get("id") or "")
        matches = [node for node in all_nodes if node.get(TYPOGRAPHY_OBSERVATION_ATTRIBUTE) == observation_id]
        if len(matches) != 1 or _local_name(matches[0].tag) != "text":
            skipped.append({"id": observation_id, "reason": "candidate_binding_not_unique"})
            continue
        target = matches[0]
        if "".join(target.itertext()) != observation.get("text_verbatim"):
            skipped.append({"id": observation_id, "reason": "candidate_text_mismatch"})
            continue
        font_targets = _text_font_targets(target)
        bbox = observation.get("bbox_target")
        if font_targets is None or not isinstance(bbox, list) or len(bbox) != 4:
            skipped.append({"id": observation_id, "reason": "unsupported_candidate_typography"})
            continue
        width = float(bbox[2]) * output_width / canvas_width
        height = float(bbox[3]) * output_height / canvas_height
        if width <= 0 or height <= 0:
            skipped.append({"id": observation_id, "reason": "invalid_source_geometry"})
            continue
        font_nodes, current_size = font_targets
        candidates.append((observation_id, target, font_nodes, current_size, (width, height)))

    if not candidates:
        return skipped

    # A stylesheet can override SVG presentation attributes, so do not fit against ambiguous CSS sizing.
    if any(
        _local_name(node.tag) == "style"
        and re.search(r"font-size\s*:", "".join(node.itertext()), flags=re.IGNORECASE)
        for node in all_nodes
    ):
        return skipped + [{"id": item[0], "reason": "stylesheet_controls_font_size"} for item in candidates]

    from PIL import Image, ImageChops

    original_root = deepcopy(root)
    measurement_root = deepcopy(root)
    element_indices = {id(node): index for index, node in enumerate(all_nodes)}
    authorized: set[int] = set()
    fit_results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix=".reconstruction-typography-", dir=svg_path.parent) as temp_name:
        temp_dir = Path(temp_name)
        baseline_png = temp_dir / "baseline.png"
        try:
            raster.render_svg_to_png(svg_path, baseline_png)
        except Exception as exc:  # fail closed; generic finalize can still proceed unchanged
            return skipped + [{"reason": "candidate_render_failed", "detail": str(exc)}]

        for observation_id, target, font_nodes, current_size, source_size in candidates:
            hidden_root = deepcopy(measurement_root)
            hidden_nodes = [
                node for node in hidden_root.iter()
                if isinstance(node.tag, str)
                and node.get(TYPOGRAPHY_OBSERVATION_ATTRIBUTE) == observation_id
            ]
            if len(hidden_nodes) != 1:
                skipped.append({"id": observation_id, "reason": "candidate_binding_not_unique"})
                continue
            hidden_node = hidden_nodes[0]
            style = hidden_node.get("style", "").rstrip(";")
            hidden_node.set("style", f"{style};display:none!important" if style else "display:none!important")
            hidden_png = temp_dir / f"hidden-{len(fit_results)}.png"
            with tempfile.NamedTemporaryFile(
                prefix=".reconstruction-typography-", suffix=".svg", dir=svg_path.parent, delete=False
            ) as temporary_svg:
                hidden_svg = Path(temporary_svg.name)
            try:
                # The browser renderer compares inline SVG in HTML; preserve its default SVG namespace.
                ET.register_namespace("", "http://www.w3.org/2000/svg")
                ET.ElementTree(hidden_root).write(hidden_svg, encoding="utf-8", xml_declaration=True)
                raster.render_svg_to_png(hidden_svg, hidden_png)
                with Image.open(baseline_png) as visible, Image.open(hidden_png) as hidden:
                    if visible.size != hidden.size:
                        raise ValueError("renderer output dimensions changed during typography measurement")
                    ink_box = ImageChops.difference(visible.convert("RGB"), hidden.convert("RGB")).getbbox()
            except Exception as exc:  # fail closed; this target remains byte-for-byte untouched
                skipped.append({"id": observation_id, "reason": "target_render_failed", "detail": str(exc)})
                continue
            finally:
                hidden_svg.unlink(missing_ok=True)
            if ink_box is None:
                skipped.append({"id": observation_id, "reason": "candidate_text_not_visible"})
                continue

            candidate_size = (float(ink_box[2] - ink_box[0]), float(ink_box[3] - ink_box[1]))
            fitted_size = _font_size_for_fit(current_size, candidate_size, source_size)
            # P2's exact scale can chase renderer pixel rounding on repeated finalizes.
            if fitted_size <= 0 or math.isclose(fitted_size, current_size, rel_tol=0.01, abs_tol=1e-4):
                skipped.append({"id": observation_id, "reason": "already_at_source_geometry"})
                continue
            formatted_size = f"{fitted_size:.4f}".rstrip("0").rstrip(".")
            for node in font_nodes:
                node.set("font-size", formatted_size)
            authorized.update(element_indices[id(node)] for node in font_nodes)
            fit_results.append(
                {
                    "id": observation_id,
                    "font_size_before": current_size,
                    "font_size_after": fitted_size,
                    "candidate_ink_px": list(candidate_size),
                    "source_ink_px": [round(source_size[0], 4), round(source_size[1], 4)],
                }
            )

    if not fit_results:
        return skipped
    _validate_font_size_only(original_root, root, authorized)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    return fit_results + skipped


def apply_reconstruction_typography_fit(project_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Fit only packet-backed, uniquely marked reconstruction text before generic finalize/copyfit."""
    project_dir = project_dir.resolve()
    try:
        blueprint = _load_json(project_dir / "blueprint.json")
        plan = _load_json(project_dir / "slide_visual_plan.json")
        canvas_key = _project_canvas_key(project_dir)
    except (OSError, ValueError):
        return {"fitted": [], "skipped": []}
    plan_slides = plan.get("slides")
    if not isinstance(plan_slides, list):
        return {"fitted": [], "skipped": []}
    fitted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for plan_slide in plan_slides:
        if not isinstance(plan_slide, dict) or plan_slide.get("source_observations") is None:
            continue
        try:
            slide_id = int(plan_slide.get("slide_id") or 0)
        except (TypeError, ValueError):
            skipped.append({"slide_id": None, "reason": "invalid_slide_id"})
            continue
        blueprint_slide = _slide_by_id(blueprint.get("slides"), slide_id, "id")
        try:
            observations = normalize_reconstruction_observations(
                project_dir,
                blueprint_slide=blueprint_slide,
                plan_slide=plan_slide,
                canvas_key=canvas_key,
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            skipped.append({"slide_id": slide_id, "reason": "source_observations_untrusted", "detail": str(exc)})
            continue
        if observations is None:
            continue
        try:
            packet = _load_json(project_dir / "executor_packets" / f"slide_{slide_id:02d}.json")
        except (OSError, ValueError) as exc:
            skipped.append({"slide_id": slide_id, "reason": "executor_packet_unreadable", "detail": str(exc)})
            continue
        if packet.get("reconstruction_observations") != observations:
            skipped.append({"slide_id": slide_id, "reason": "executor_packet_missing_or_stale"})
            continue
        svg_path = project_dir / "svg_output" / f"slide_{slide_id:02d}.svg"
        if not svg_path.is_file():
            skipped.append({"slide_id": slide_id, "reason": "authored_svg_missing"})
            continue
        result = _fit_svg_from_observations(svg_path, observations)
        fitted.extend({"slide_id": slide_id, **item} for item in result if "font_size_after" in item)
        skipped.extend({"slide_id": slide_id, **item} for item in result if "font_size_after" not in item)
    return {"fitted": fitted, "skipped": skipped}
