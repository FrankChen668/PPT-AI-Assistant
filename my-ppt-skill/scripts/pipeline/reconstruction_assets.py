"""Deterministic source-faithful asset routing for the existing reconstruction path.

Two responsibilities only:

1. turn an approved route on a binding reconstruction observation into a byte-stable crop cut
   from the SHA-pinned visual reference;
2. reconcile the pictures that actually landed in a native PPTX against those approved routes,
   so a routed asset is justified by provenance instead of by a model-written label.

Eligibility is never recomputed here: the normalized observation pack from
``reconstruction_observations`` stays the single owner of binding, isolation and geometry, and
this module only consumes it. A route that is not provably eligible fails closed.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image
from quality.svg_source import choose_svg_dir

from pipeline.reconstruction_observations import (
    ROUTE_SOURCE_FAITHFUL_ASSET,
    normalize_reconstruction_observations,
    resolve_visual_reference,
)

ASSET_SCHEMA_VERSION = "reconstruction-assets-v1"
ROUTED_ASSET_DIR = Path("assets") / "routed"
GEOMETRY_TOLERANCE = 0.01  # fraction of the slide, applied to each edge size and to the centre
# Safety ceiling for this repo's own forbidden boundary, not a definition of what counts as a local
# visual: above it a "crop" would be region rasterisation. Which fraction genuinely marks the product
# line between the two is still an Owner decision.
MAX_TARGET_AREA_FRACTION = 0.25
_SAFE_OBJECT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SVG_SLIDE_NAME = re.compile(r"^slide_(\d+)\.svg$")
# Which deck a caller means. Resolving the delivered one is correct when the question is "where did the
# exported file put this slide"; it is wrong before finalize, where svg_final still describes the
# previous delivery and only svg_output knows about the page being authored now.
DECK_DELIVERED = "delivered"
DECK_AUTHORED = "authored"


def _deck_source_dir(project_dir: Path, deck_source: str) -> Path:
    """The directory whose ``slide_NN.svg`` list answers the caller's deck question."""
    if deck_source == DECK_AUTHORED:
        return choose_svg_dir(Path(project_dir), "svg_output")
    if deck_source == DECK_DELIVERED:
        return choose_svg_dir(Path(project_dir), None)
    raise ValueError(f"unknown deck source {deck_source!r}; use DECK_DELIVERED or DECK_AUTHORED")


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    return payload if isinstance(payload, dict) else {}


def _slides_by_id(payload: dict[str, Any], id_key: str) -> dict[int, dict[str, Any]]:
    rows = payload.get("slides")
    if not isinstance(rows, list):
        return {}
    indexed: dict[int, dict[str, Any]] = {}
    for position, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        raw_id = row.get(id_key)
        try:
            slide_id = int(raw_id if raw_id is not None else position + 1)
        except (TypeError, ValueError):
            continue
        indexed[slide_id] = row
    return indexed


def _slide_svg_name(slide_id: int) -> str:
    """The file name the rest of the pipeline gives one slide's SVG."""
    return f"slide_{slide_id:02d}.svg"


def _deck_positions(svg_dir: Path, declared_ids: list[int]) -> dict[int, int]:
    """Rank each declared slide id in the order the exported PPTX will place it.

    The deck is the sorted SVG list of the directory the exporter reads, and one slide is added per
    file in exactly that order (``ppt-ai-core/scripts/svg_to_pptx/pptx_discovery.py:45`` then
    ``pptx_builder.py:193``). ``svg_dir`` is that directory, resolved by the caller through
    ``_deck_source_dir`` - the delivered deck for QA (``svg_final`` once finalize has copied the authored
    pages into it, otherwise ``svg_output``), the authored deck for a packet written before finalize - so a
    delivered slide's position is the rank of its file name in the deck its caller means, never the rank of a
    planning file's array. Reading the wrong one of the two rejected byte-exact crops that had landed
    exactly where their packet said. The core exporter never reads
    ``blueprint.json``, which is why no planning file's array order may be used as a stand-in for it: a
    blueprint whose slides are not ascending by id would otherwise flip the deck and reject assets that
    landed correctly. Names are ranked the way the exporter ranks them, so the zero-padded naming
    convention is part of the contract instead of an assumed numeric order. Before authoring there are
    no SVGs to read, and the same name ordering is applied to the ids the blueprint declares.
    """
    positions: dict[int, int] = {}
    if svg_dir.is_dir():
        present = sorted(path.name for path in svg_dir.glob("*.svg"))
        if present:
            for position, name in enumerate(present):
                match = _SVG_SLIDE_NAME.match(name)
                if match:
                    positions.setdefault(int(match.group(1)), position)
            return positions
    for position, slide_id in enumerate(sorted(set(declared_ids), key=_slide_svg_name)):
        positions[slide_id] = position
    return positions


def _routed_plan_slides(
    project_dir: Path,
    canvas_key: str,
    only_slide_id: int | None = None,
    deck_source: str = DECK_DELIVERED,
) -> list[tuple[int, int, dict[str, Any], dict[str, Any]]]:
    """Yield (slide_id, deck_index, plan_slide, normalized_observations) for routed plan slides.

    ``deck_index`` is where that slide lands in the exported deck, which is what PPTX picture
    positions can be matched against. ``only_slide_id`` scopes the walk to one slide so a per-slide
    consumer never trips on, or inherits, another slide's plan.
    """
    plan = _load_json(project_dir / "slide_visual_plan.json")
    blueprint = _load_json(project_dir / "blueprint.json")
    rows = plan.get("slides")
    if not isinstance(rows, list):
        return []
    blueprint_slides = _slides_by_id(blueprint, "id")
    deck_source_dir = _deck_source_dir(project_dir, deck_source)
    deck_positions = _deck_positions(deck_source_dir, list(blueprint_slides))
    if (
        deck_source == DECK_AUTHORED
        and only_slide_id is not None
        and only_slide_id in blueprint_slides
        and only_slide_id not in deck_positions
    ):
        # Incremental page-by-page authoring: earlier slides may already exist in svg_output/
        # while the target slide is being generated for the first time.
        present_names = {
            path.name for path in deck_source_dir.glob("*.svg")
        } if deck_source_dir.is_dir() else set()
        present_names.add(_slide_svg_name(only_slide_id))
        deck_positions = {}
        for position, name in enumerate(sorted(present_names)):
            match = _SVG_SLIDE_NAME.match(name)
            if match:
                deck_positions.setdefault(int(match.group(1)), position)
    resolved: list[tuple[int, int, dict[str, Any], dict[str, Any]]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        observations = row.get("source_observations")
        if not isinstance(observations, dict):
            continue
        objects = observations.get("objects")
        if not isinstance(objects, list):
            continue
        if not any(
            isinstance(item, dict) and str(item.get("route") or "") == ROUTE_SOURCE_FAITHFUL_ASSET
            for item in objects
        ):
            continue
        try:
            slide_id = int(row.get("slide_id") or index + 1)
        except (TypeError, ValueError):
            continue
        if only_slide_id is not None and slide_id != only_slide_id:
            continue
        blueprint_slide = blueprint_slides.get(slide_id)
        if blueprint_slide is None:
            raise ValueError(f"routed asset plan slide has no blueprint slide: {slide_id}")
        if slide_id not in deck_positions:
            raise ValueError(
                f"routed asset slide {slide_id} has no position in the deck this caller means: "
                f"{deck_source_dir.name} defines that deck but holds no {_slide_svg_name(slide_id)}"
            )
        normalized = normalize_reconstruction_observations(
            project_dir,
            blueprint_slide=blueprint_slide,
            plan_slide=row,
            canvas_key=canvas_key,
        )
        if normalized is None:
            continue
        resolved.append((slide_id, deck_positions[slide_id], row, normalized))
    return resolved


def _crop_png(body: bytes, box: list[Any]) -> bytes:
    integers = []
    for value in box:
        if float(value) != int(value):
            raise ValueError(f"routed asset crop box must be whole source pixels: {box}")
        integers.append(int(value))
    x, y, width, height = integers
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        raise ValueError(f"routed asset crop box is not a positive region: {box}")
    with Image.open(io.BytesIO(body)) as image:
        frame_width, frame_height = image.size
        if x + width > frame_width or y + height > frame_height:
            raise ValueError(
                f"routed asset crop box {box} exceeds source frame {frame_width}x{frame_height}"
            )
        region = image.convert("RGBA").crop((x, y, x + width, y + height))
        buffer = io.BytesIO()
        region.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()


def _object_id_or_raise(value: str) -> str:
    if not _SAFE_OBJECT_ID.match(value):
        raise ValueError(f"routed asset object_id is not a safe artifact name: {value}")
    return value


def approved_routes(
    project_dir: Path,
    canvas_key: str,
    slide_id: int | None = None,
    deck_source: str = DECK_DELIVERED,
) -> list[dict[str, Any]]:
    """Derive the approved routed assets from the plan, with their crop bytes and placement.

    Slide geometry is normalised against the target canvas so it can be compared with a PPTX
    shape without assuming a pixel-to-EMU factor. Nothing is read back from generated output.
    ``slide_id`` narrows the result to one slide; deck-level callers leave it out. ``deck_source``
    says which deck the returned ``slide_index`` is a position in: the delivered one for QA, the
    authored one for a packet being written before finalize.
    """
    project_dir = Path(project_dir).resolve()
    routes: list[dict[str, Any]] = []
    plan_slides = _routed_plan_slides(
        project_dir, canvas_key, only_slide_id=slide_id, deck_source=deck_source
    )
    for declared_slide_id, deck_index, _row, normalized in plan_slides:
        source_id = str(normalized.get("source_id") or "")
        source_sha = str(normalized.get("source_sha256") or "")
        target_frame = normalized.get("target_frame") or {}
        canvas_width = float(target_frame.get("width") or 0)
        canvas_height = float(target_frame.get("height") or 0)
        if canvas_width <= 0 or canvas_height <= 0:
            raise ValueError(f"routed asset slide {declared_slide_id} has no resolved target canvas")
        body: bytes | None = None
        for item in normalized.get("objects") or []:
            if str(item.get("route") or "") != ROUTE_SOURCE_FAITHFUL_ASSET:
                continue
            object_id = _object_id_or_raise(str(item.get("id") or ""))
            if item.get("binding") != "binding":
                raise ValueError(
                    f"routed asset {object_id} is not a binding observation: "
                    f"binding={item.get('binding')!r} unresolved={item.get('unresolved_reasons')!r}"
                )
            if item.get("kind") != "asset":
                raise ValueError(
                    f"routed asset {object_id} must be an asset observation, got {item.get('kind')!r}"
                )
            box = item.get("bbox_source_px")
            target = item.get("bbox_target")
            if not isinstance(box, list) or len(box) != 4:
                raise ValueError(f"routed asset {object_id} has no bbox_source_px to crop")
            if not isinstance(target, list) or len(target) != 4:
                raise ValueError(f"routed asset {object_id} has no bbox_target to place the crop at")
            target_area = float(target[2]) * float(target[3])
            area_fraction = target_area / (canvas_width * canvas_height)
            if area_fraction > MAX_TARGET_AREA_FRACTION:
                raise ValueError(
                    f"routed asset {object_id} would cover {area_fraction:.3f} of the canvas, above "
                    f"the {MAX_TARGET_AREA_FRACTION} ceiling; a source-faithful asset is a local "
                    "visual, and anything larger is region rasterisation"
                )
            if body is None:
                body = resolve_visual_reference(project_dir, source_id)[1]
            crop_bytes = _crop_png(body, box)
            crop_sha = hashlib.sha256(crop_bytes).hexdigest()
            routes.append(
                {
                    "object_id": object_id,
                    "route": ROUTE_SOURCE_FAITHFUL_ASSET,
                    "slide_index": deck_index,
                    "slide_id": declared_slide_id,
                    "source_id": source_id,
                    "source_sha256": source_sha,
                    "bbox_source_px": [float(value) for value in box],
                    "bbox_target": [float(value) for value in target],
                    "crop_sha256": crop_sha,
                    "crop_path": (ROUTED_ASSET_DIR / f"{object_id}-{crop_sha[:16]}.png").as_posix(),
                    "crop_width_px": int(box[2]),
                    "crop_height_px": int(box[3]),
                    "normalised_rect": (
                        float(target[0]) / canvas_width,
                        float(target[1]) / canvas_height,
                        float(target[2]) / canvas_width,
                        float(target[3]) / canvas_height,
                    ),
                    "isolation_status": str(item.get("isolation_status") or ""),
                    "provenance": str(item.get("provenance") or ""),
                    "_crop_bytes": crop_bytes,
                }
            )
    _refuse_rasterising_composition(routes)
    return routes


def _refuse_rasterising_composition(routes: list[dict[str, Any]]) -> None:
    """Bound what one slide's routes cover *together*, not only one at a time.

    A per-object ceiling alone leaves this repo's forbidden boundary reachable by composition: several
    crops each under the ceiling can still tile the whole page. Areas are summed rather than unioned, so
    overlapping routes count twice — a deliberately conservative reading of a guard whose purpose is to
    refuse region rasterisation.
    """
    totals: dict[int, float] = {}
    for route in routes:
        _left, _top, width, height = route["normalised_rect"]
        slide_id = int(route["slide_id"])
        totals[slide_id] = totals.get(slide_id, 0.0) + float(width) * float(height)
    for slide_id, total in sorted(totals.items()):
        if total > MAX_TARGET_AREA_FRACTION:
            raise ValueError(
                f"the routed assets on slide {slide_id} would together cover {total:.3f} of the canvas, "
                f"above the {MAX_TARGET_AREA_FRACTION} ceiling; each crop may be a local visual but a page "
                "composed of them is region rasterisation"
            )


def materialise_routed_assets(
    project_dir: Path,
    canvas_key: str,
    slide_id: int | None = None,
    deck_source: str = DECK_DELIVERED,
) -> dict[str, Any]:
    """Write the approved crops and return the packet-facing routing record for one slide."""
    project_dir = Path(project_dir).resolve()
    routes = approved_routes(project_dir, canvas_key, slide_id=slide_id, deck_source=deck_source)
    assets: list[dict[str, Any]] = []
    for route in routes:
        payload = route.pop("_crop_bytes")
        artifact = project_dir / route["crop_path"]
        artifact.parent.mkdir(parents=True, exist_ok=True)
        if not artifact.exists() or artifact.read_bytes() != payload:
            artifact.write_bytes(payload)
        assets.append({key: value for key, value in route.items() if not key.startswith("_")})
    return {
        "schema_version": ASSET_SCHEMA_VERSION,
        "source_sha256": assets[0]["source_sha256"] if assets else "",
        "assets": assets,
    }


def _rects_agree(one: tuple[float, float, float, float], other: tuple[float, float, float, float]) -> bool:
    ox, oy, ow, oh = one
    px, py, pw, ph = other
    if abs(ow - pw) > GEOMETRY_TOLERANCE or abs(oh - ph) > GEOMETRY_TOLERANCE:
        return False
    centre_x_ok = abs((ox + ow / 2) - (px + pw / 2)) <= GEOMETRY_TOLERANCE
    centre_y_ok = abs((oy + oh / 2) - (py + ph / 2)) <= GEOMETRY_TOLERANCE
    return centre_x_ok and centre_y_ok


def match_pictures(pictures: list[dict[str, Any]], routes: list[dict[str, Any]]) -> dict[str, Any]:
    """Pair every native picture with exactly one approved route.

    Matching is by embedded bytes plus placed geometry, so the same crop sitting in the wrong
    box, a stale crop from an earlier freeze, and an accidental picture all stay unmatched.
    Each route is consumed once, which is what keeps one authorised picture plus one stray
    picture blocking rather than averaging out. A picture QA could not measure is unmatched by
    definition: nothing about it can be proven, so it cannot be justified.
    """
    remaining = list(routes)
    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for picture in pictures:
        if not picture["readable"]:
            unmatched.append(picture)
            continue
        hit = next(
            (
                route
                for route in remaining
                if route["crop_sha256"] == picture["sha256"]
                and route["slide_index"] == picture["slide_index"]
                and _rects_agree(route["normalised_rect"], picture["normalised_rect"])
            ),
            None,
        )
        if hit is None:
            unmatched.append(picture)
            continue
        remaining.remove(hit)
        matched.append(
            {
                "object_id": hit["object_id"],
                "slide_index": picture["slide_index"],
                "crop_sha256": hit["crop_sha256"],
            }
        )
    return {
        "matched": matched,
        "unmatched_pictures": unmatched,
        "missing_routes": [route["object_id"] for route in remaining],
        "picture_count": len(pictures),
        "route_count": len(routes),
        "provenance_verified": bool(routes) and not unmatched and not remaining,
    }


def reconcile_native_pictures(
    project_dir: Path,
    canvas_key: str,
    pictures: list[tuple[int, Any]],
    slide_width: int,
    slide_height: int,
) -> dict[str, Any] | None:
    """Compare delivered pictures against approved routes.

    Returns ``None`` when nothing is routed, which is the historical picture behaviour. A plan whose
    routes cannot be derived comes back as an attributable error, because the authoring artifact is
    broken and callers run this inside deck-wide QA, where a traceback would hide every other finding.
    A delivered picture whose bytes or extents cannot be read is not a plan failure: it stays an
    unmatched picture, because nothing about it can be proven.
    """
    try:
        routes = approved_routes(project_dir, canvas_key)
    except ValueError as exc:
        return _failure_verdict(
            "native-pptx-routed-asset-plan-invalid",
            f"Approved routed assets could not be derived from the plan: {exc}",
            len(pictures),
        )
    if not routes:
        return None
    records: list[dict[str, Any]] = []
    for slide_index, shape in pictures:
        try:
            records.append(picture_record(shape, slide_index, slide_width, slide_height))
        except (ValueError, TypeError, AttributeError) as exc:
            records.append(unreadable_picture_record(slide_index, exc))
    verdict = match_pictures(records, routes)
    unreadable = [item for item in verdict["unmatched_pictures"] if not item["readable"]]
    findings: list[dict[str, str]] = []
    if verdict["unmatched_pictures"]:
        message = (
            f"Native PPTX contains {len(verdict['unmatched_pictures'])} picture shape(s) that do not "
            "reconcile to an approved source-faithful asset route."
        )
        if unreadable:
            message += " " + "; ".join(
                f"the picture on slide {item['slide_index']} could not be measured ({item['reason']})"
                for item in unreadable
            )
        findings.append(
            {
                "severity": "warning",
                "code": "native-pptx-has-pictures",
                "message": message,
            }
        )
    if verdict["missing_routes"]:
        findings.append(
            {
                "severity": "warning",
                "code": "native-pptx-routed-asset-missing",
                "message": "Approved routed asset(s) never landed in the native PPTX: "
                + ", ".join(sorted(verdict["missing_routes"])),
            }
        )
    return {
        "provenance_verified": verdict["provenance_verified"],
        "matched_object_ids": sorted(str(item["object_id"]) for item in verdict["matched"]),
        "unmatched_picture_count": len(verdict["unmatched_pictures"]),
        "unmeasurable_picture_count": len(unreadable),
        "missing_route_object_ids": sorted(verdict["missing_routes"]),
        "picture_count": verdict["picture_count"],
        "route_count": verdict["route_count"],
        "findings": findings,
    }


def _failure_verdict(code: str, message: str, picture_count: int) -> dict[str, Any]:
    """A reconciliation that never ran, in the same shape as one that did.

    One metric key may not carry two shapes, so the failure verdict fills every field - but only with what
    is actually known. The delivered pictures were counted by the caller, so that number is real; nothing
    was justified because nothing could be checked, so they all count as unmatched. Which routes were
    approved is unknowable here, and saying ``None`` beats publishing a ``0`` nobody measured.
    """
    return {
        "provenance_verified": False,
        "matched_object_ids": [],
        "unmatched_picture_count": picture_count,
        "unmeasurable_picture_count": 0,
        "missing_route_object_ids": None,
        "picture_count": picture_count,
        "route_count": None,
        "findings": [{"severity": "error", "code": code, "message": message}],
    }


def picture_record(shape: Any, slide_index: int, slide_width: int, slide_height: int) -> dict[str, Any]:
    """What QA can see of one delivered picture: its bytes, where it sits, and that it was readable."""
    return {
        "slide_index": slide_index,
        "readable": True,
        "sha256": hashlib.sha256(shape.image.blob).hexdigest(),
        "normalised_rect": (
            float(shape.left) / float(slide_width),
            float(shape.top) / float(slide_height),
            float(shape.width) / float(slide_width),
            float(shape.height) / float(slide_height),
        ),
    }


def unreadable_picture_record(slide_index: int, error: Exception) -> dict[str, Any]:
    """A delivered picture QA could not measure. It carries no bytes and can never be justified.

    The reason travels with it, because "a picture could not be read" and "a picture is unjustified"
    have to stay distinguishable in the report.
    """
    return {
        "slide_index": slide_index,
        "readable": False,
        "reason": f"{type(error).__name__}: {error}",
    }
