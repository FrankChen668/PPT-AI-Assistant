"""Deterministic ink-geometry measurement inside a declared rectangle of a source raster.

The Owner ruling of 2026-09-28 makes rendered typography geometry in the source image the binding
truth for the Typography Gate, because this product's reconstruction input is a raster rather than
a deck. This module is deliberately narrow: it bounds the pixels inside a declared window that
contrast with the window's own border background. It never identifies characters, and it must not
grow into an OCR, feature-matching or segmentation subsystem.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

from PIL import Image

# Row gaps split text lines and column gaps split neighbouring objects that share a line. Both are
# calibrated against the seen frames and frozen in the Typography freeze manifest, not guessed.
BAND_BREAK_ROWS = 2
BLOCK_BREAK_COLS = 12

# The outermost ring of the declared window is never measured as content: it is the containment
# check. Background comes from this ring, and ink reaching it means the object runs out of the
# window, so its geometry cannot be attributed to the declared object.
CONTAINMENT_RING_PX = 2

# A declared text object whose interior is almost entirely ink is not text-shaped. The bound is
# loose enough for dense CJK glyph coverage and only refuses solid fills.
MAX_INTERIOR_INK_FRACTION = 0.9

# Vertical gap within which a following line band is still another line of the same object rather
# than a different object. Calibrated on the two seen frames: it has to exceed the leading between
# lines of one paragraph and stay below the gap between separate labels.
GROUP_LINE_GAP_PX = 14

# The declared box is the measurement window, with no silent enlargement: if the object's ink
# touches the declared edge the window is cutting it, and the honest answer is a refusal. A
# declaration that does not contain its object cannot be rescued by widening the window, because
# the widening is exactly what hides a wrong declaration.

DEFAULT_LUMA_THRESHOLD = 40

# The object's own ink colour is read off the strongest-contrast pixels in the window, and only
# pixels within this colour tolerance of it are measured. Both are frozen with the method.
STRONGEST_PIXELS = 400
COLOUR_TOLERANCE = 48

# Seed displacement sweep. A declared rectangle is only an approximate window onto the object, so
# the measurement is repeated with the window moved and enlarged. Windows that lose ink to their
# own edge, or fall outside the frame, are not evidence about the object and are counted apart.
# The pad ladder doubles as the isolation-depth probe: the largest pad at which every smaller pad
# still returns the same ink is how far the object sits from whatever else is in the frame.
DEFAULT_PADS: tuple[int, ...] = (0, 1, 2, 3, 4, 6, 8, 12, 16)
DEFAULT_TRANSLATION_SHIFTS: tuple[tuple[int, int], ...] = (
    (-16, 0),
    (16, 0),
    (0, -16),
    (0, 16),
    (-8, -8),
    (8, 8),
    (-8, 8),
    (8, -8),
)
DEFAULT_THRESHOLDS: tuple[int, ...] = (24, 40, 64)
MIN_EVIDENCE_RUN_RATIO = 0.5

# How much clean margin an object must have before its geometry is trusted. Calibrated from the
# two seen frames in the freeze manifest, not assumed: it is the largest floor that still leaves
# both families with objects in more than one text condition.
MIN_ISOLATION_DEPTH_PX = 4

STATUS_MEASURABLE = "MEASURABLE"
STATUS_ADVISORY = "ADVISORY"
STATUS_NOT_MEASURABLE = "NOT_MEASURABLE"


def luma(red: int, green: int, blue: int) -> int:
    """Integer ITU-R BT.601 luma, specified here so results do not depend on library internals."""

    return (red * 299 + green * 587 + blue * 114) // 1000


def _rounded_box(box: Sequence[float], image: Image.Image) -> tuple[int, int, int, int]:
    if len(box) != 4:
        raise ValueError(f"box must be [left, top, right, bottom], got {list(box)}")
    left, top, right, bottom = (int(round(float(value))) for value in box)
    if right <= left or bottom <= top:
        raise ValueError(f"box is empty after rounding: {box} -> {[left, top, right, bottom]}")
    if left < 0 or top < 0 or right > image.width or bottom > image.height:
        raise ValueError(
            f"box {box} escapes the {image.width}x{image.height} frame; refusing to pad silently"
        )
    if right - left <= 2 * CONTAINMENT_RING_PX or bottom - top <= 2 * CONTAINMENT_RING_PX:
        raise ValueError(f"box {box} is too small to carry a {CONTAINMENT_RING_PX}px containment ring")
    return left, top, right, bottom


def _group_runs(present: Iterable[int], *, break_after: int) -> list[tuple[int, int]]:
    """Maximal inclusive runs of ``present`` values, closing on a gap of more than ``break_after``."""

    values = sorted(set(present))
    runs: list[tuple[int, int]] = []
    for value in values:
        if runs and value - runs[-1][1] <= break_after:
            runs[-1] = (runs[-1][0], value)
        else:
            runs.append((value, value))
    return runs


def measure_ink_region(
    image: Image.Image,
    box: Sequence[float],
    *,
    threshold: int = DEFAULT_LUMA_THRESHOLD,
    band_break_rows: int = BAND_BREAK_ROWS,
    block_break_cols: int = BLOCK_BREAK_COLS,
    ring_px: int = CONTAINMENT_RING_PX,
) -> dict[str, Any]:
    """Bound the ink inside ``box`` and describe its line bands, without interpreting content."""

    left, top, right, bottom = _rounded_box(box, image)
    crop = image.convert("RGB").crop((left, top, right, bottom))
    width, height = crop.size
    pixels = list(crop.getdata())

    def at(x: int, y: int) -> tuple[int, int, int]:
        return pixels[y * width + x]

    ring_positions = [
        (x, y)
        for x in range(width)
        for y in range(height)
        if x < ring_px or y < ring_px or x >= width - ring_px or y >= height - ring_px
    ]
    ring_counts = Counter(at(x, y) for x, y in ring_positions)
    best = max(ring_counts.values())
    background = min(value for value, count in ring_counts.items() if count == best)
    background_luma = luma(*background)
    ring_uniform = sum(
        1 for x, y in ring_positions if abs(luma(*at(x, y)) - background_luma) < threshold / 2
    )
    ring_uniformity = round(ring_uniform / len(ring_positions), 4)

    def contrast(pixel: tuple[int, int, int]) -> int:
        return luma(*pixel) - background_luma

    # Text has its own ink colour; a card border, a divider or a filled chip is a different colour
    # even when it contrasts just as strongly against the background. The colour is read off the
    # highest-contrast pixels rather than the most frequent ones: a solid icon contributes thousands
    # of one exact colour while anti-aliased glyph cores contribute few of each, so frequency would
    # pick the icon and measure the wrong object.
    contrasts = sorted(
        (
            (abs(contrast(at(x, y))), at(x, y))
            for y in range(height)
            for x in range(width)
        ),
        reverse=True,
    )
    strongest = [
        pixel
        for _, pixel in contrasts[:STRONGEST_PIXELS]
        if abs(contrast(pixel)) >= threshold
    ]
    if strongest:
        strong_counts = Counter(strongest)
        strong_best = max(strong_counts.values())
        object_colour = min(value for value, count in strong_counts.items() if count == strong_best)
    else:
        object_colour = background

    def is_ink(pixel: tuple[int, int, int]) -> bool:
        return (
            abs(contrast(pixel)) >= threshold
            and max(abs(pixel[i] - object_colour[i]) for i in range(3)) <= COLOUR_TOLERANCE
        )

    ring_ink = [(x, y) for x, y in ring_positions if is_ink(at(x, y))]

    ink_by_row: dict[int, list[int]] = {}
    interior_pixels = 0
    darker = 0
    lighter = 0
    for y in range(ring_px, height - ring_px):
        row: list[int] = []
        for x in range(ring_px, width - ring_px):
            interior_pixels += 1
            delta = contrast(at(x, y))
            if not is_ink(at(x, y)):
                continue
            if delta < 0:
                darker += 1
            else:
                lighter += 1
            row.append(x)
        if row:
            ink_by_row[y] = row

    sides: list[str] = []
    for x, y in ring_ink:
        if x < ring_px and "left" not in sides:
            sides.append("left")
        if y < ring_px and "top" not in sides:
            sides.append("top")
        if x >= width - ring_px and "right" not in sides:
            sides.append("right")
        if y >= height - ring_px and "bottom" not in sides:
            sides.append("bottom")
    sides.sort(key=("top", "bottom", "left", "right").index)

    base = {
        "box": [left, top, right, bottom],
        "background": list(background),
        "object_colour": list(object_colour),
        "threshold": threshold,
        "ring_uniformity": ring_uniformity,
        "ink_pixels": len(ring_ink) + sum(len(row) for row in ink_by_row.values()),
        "interior_ink_pixels": sum(len(row) for row in ink_by_row.values()),
        "interior_ink_fraction": round(
            sum(len(row) for row in ink_by_row.values()) / max(interior_pixels, 1), 4
        ),
        "touches_boundary": bool(sides),
        "boundary_sides": sides,
    }

    if not ink_by_row:
        return {
            **base,
            "polarity": "none",
            "ink_bbox": None,
            "ink_width": 0,
            "ink_height": 0,
            "bands": [],
            "band_count": 0,
            "block_count": 0,
            "group_count": 0,
            "object_bbox": None,
            "object_width": 0,
            "object_height": 0,
            "object_band_count": 0,
            "object_lines": [],
            "object_touches_boundary": False,
            "object_boundary_sides": [],
            "object_ink_pixels": 0,
        }

    all_x = [x for row in ink_by_row.values() for x in row]
    all_y = list(ink_by_row)
    ink_left, ink_right = min(all_x), max(all_x)
    ink_top, ink_bottom = min(all_y), max(all_y)

    bands: list[dict[str, Any]] = []
    for start, end in _group_runs(ink_by_row, break_after=band_break_rows):
        rows = range(start, end + 1)
        band_columns = sorted({x for y in rows for x in ink_by_row.get(y, [])})
        blocks = []
        for block_start, block_end in _group_runs(band_columns, break_after=block_break_cols):
            block_ink = sum(
                1 for y in rows for x in ink_by_row.get(y, []) if block_start <= x <= block_end
            )
            blocks.append(
                {
                    "left": left + block_start,
                    "right": left + block_end + 1,
                    "width": block_end - block_start + 1,
                    "ink_pixels": block_ink,
                }
            )
        bands.append(
            {"top": top + start, "bottom": top + end + 1, "height": end - start + 1, "blocks": blocks}
        )

    centre_x = (left + right) / 2
    centre_y = (top + bottom) / 2

    # Group the line bands into objects. A band continues the object above it when it follows
    # closely enough to be another line of the same block and overlaps it horizontally. Anything
    # else in the window -- a card border, an icon, a sibling label -- is another object and must
    # not contribute to this one's geometry; without this, measuring a label inside a bordered card
    # would report the card.
    groups: list[dict[str, Any]] = []
    for band in bands:
        band_left = min(block["left"] for block in band["blocks"])
        band_right = max(block["right"] for block in band["blocks"])
        for group in groups:
            overlap = min(group["right"], band_right) - max(group["left"], band_left)
            narrower = min(group["right"] - group["left"], band_right - band_left)
            if (
                0 <= band["top"] - group["bottom"] <= GROUP_LINE_GAP_PX
                and narrower > 0
                and overlap * 2 >= narrower
            ):
                group["bottom"] = max(group["bottom"], band["bottom"])
                group["left"] = min(group["left"], band_left)
                group["right"] = max(group["right"], band_right)
                group["bands"].append(band)
                break
        else:
            groups.append(
                {
                    "left": band_left,
                    "right": band_right,
                    "top": band["top"],
                    "bottom": band["bottom"],
                    "bands": [band],
                }
            )

    def group_distance(group: dict[str, Any]) -> float:
        inside_x = group["left"] <= centre_x < group["right"]
        inside_y = group["top"] <= centre_y < group["bottom"]
        if inside_x and inside_y:
            return 0.0
        dx = 0.0 if inside_x else min(abs(group["left"] - centre_x), abs(group["right"] - centre_x))
        dy = 0.0 if inside_y else min(abs(group["top"] - centre_y), abs(group["bottom"] - centre_y))
        return dx + dy

    primary_group = min(groups, key=group_distance)
    object_bbox = [
        primary_group["left"],
        primary_group["top"],
        primary_group["right"],
        primary_group["bottom"],
    ]
    lines = []
    for band in primary_group["bands"]:
        own = [
            block
            for block in band["blocks"]
            if min(block["right"], object_bbox[2]) - max(block["left"], object_bbox[0]) > 0
        ] or band["blocks"]
        lines.append(
            {
                "top": band["top"],
                "bottom": band["bottom"],
                "left": min(block["left"] for block in own),
                "right": max(block["right"] for block in own),
                "blocks": len(own),
            }
        )
    object_sides = [
        side
        for side, hit in (
            # The interior scan starts one pixel inside the ring, so ink at the first scannable
            # column is what "escaping left" looks like here; comparing against the ring boundary
            # itself would make the left and top branches unreachable.
            ("left", object_bbox[0] <= left + CONTAINMENT_RING_PX),
            ("top", object_bbox[1] <= top + CONTAINMENT_RING_PX),
            ("right", object_bbox[2] >= right - CONTAINMENT_RING_PX),
            ("bottom", object_bbox[3] >= bottom - CONTAINMENT_RING_PX),
        )
        if hit
    ]

    total = darker + lighter
    if total == 0:
        polarity = "none"
    elif darker * 3 >= total * 2:
        polarity = "darker"
    elif lighter * 3 >= total * 2:
        polarity = "lighter"
    else:
        polarity = "mixed"

    return {
        **base,
        "polarity": polarity,
        "ink_bbox": [left + ink_left, top + ink_top, left + ink_right + 1, top + ink_bottom + 1],
        "ink_width": ink_right - ink_left + 1,
        "ink_height": ink_bottom - ink_top + 1,
        "bands": bands,
        "band_count": len(bands),
        "block_count": sum(len(band["blocks"]) for band in bands),
        "group_count": len(groups),
        "object_bbox": object_bbox,
        "object_width": object_bbox[2] - object_bbox[0],
        "object_height": object_bbox[3] - object_bbox[1],
        "object_band_count": len(primary_group["bands"]),
        "object_lines": lines,
        "object_touches_boundary": bool(object_sides),
        "object_boundary_sides": object_sides,
        "object_ink_pixels": sum(
            block["ink_pixels"] for band in primary_group["bands"] for block in band["blocks"]
        ),
    }


def stability_profile(
    image: Image.Image,
    box: Sequence[float],
    *,
    threshold: int = DEFAULT_LUMA_THRESHOLD,
    band_break_rows: int = BAND_BREAK_ROWS,
    block_break_cols: int = BLOCK_BREAK_COLS,
    translation_shifts: Sequence[Sequence[int]] = DEFAULT_TRANSLATION_SHIFTS,
    pads: Sequence[int] = DEFAULT_PADS,
    max_translation_pad: int = 8,
    thresholds: Sequence[int] = DEFAULT_THRESHOLDS,
) -> dict[str, Any]:
    """Re-measure the same object along three independent axes of "does the answer move?".

    The declared rectangle is only an approximate window onto the object, so anything the Gate
    claims as source truth has to survive that approximation. Each axis answers one question:

    ``isolation``    enlarging the window must not change what is seen. Growth never clips, so a
                     changed answer here means something else shares the neighbourhood.
    ``translation``  moving the window must not change what is seen, for every window that still
                     contains its ink. Windows that cut ink are not evidence about the extent.
    ``threshold``    changing the contrast cut must not move the bounds beyond a stated allowance.

    The spreads recorded here are the evidence the frozen tolerance is derived from, rather than a
    number chosen afterwards.
    """

    base_left, base_top, base_right, base_bottom = _rounded_box(box, image)
    base_box = [base_left, base_top, base_right, base_bottom]

    def run_window(dx: int, dy: int, pad: int) -> dict[str, Any]:
        window = [
            base_left + dx - pad,
            base_top + dy - pad,
            base_right + dx + pad,
            base_bottom + dy + pad,
        ]
        run: dict[str, Any] = {
            "shift": [dx, dy],
            "pad": pad,
            "window": window,
            "usable": False,
            "contains_ink": False,
        }
        if window[0] < 0 or window[1] < 0 or window[2] > image.width or window[3] > image.height:
            run["not_applicable"] = "outside_frame"
            return run
        measured = measure_ink_region(
            image,
            window,
            threshold=threshold,
            band_break_rows=band_break_rows,
            block_break_cols=block_break_cols,
        )
        run.update(
            {
                "usable": True,
                "object_bbox": measured["object_bbox"],
                "object_band_count": measured["object_band_count"],
                "object_touches_boundary": measured["object_touches_boundary"],
                "object_boundary_sides": measured["object_boundary_sides"],
                "group_count": measured["group_count"],
                "ring_uniformity": measured["ring_uniformity"],
                "contains_object": not measured["object_touches_boundary"],
                "interior_ink_pixels": measured["interior_ink_pixels"],
                "interior_ink_fraction": measured["interior_ink_fraction"],
            }
        )
        if measured["interior_ink_pixels"] == 0:
            run["usable"] = False
            run["not_applicable"] = "no_ink"
        return run

    isolation_runs = [run_window(0, 0, pad) for pad in pads]

    def clean(run: dict[str, Any]) -> bool:
        return bool(run["usable"]) and bool(run["contains_object"])

    # Isolation depth: the largest enlargement for which that window and every smaller one still
    # see the same ink, cleanly. Growing a window never clips, so a change here means something
    # else in the frame entered view -- this number is how far the object sits from its neighbours,
    # measured rather than assumed, and it is what the frozen depth floor is checked against.
    reference_bbox = isolation_runs[0].get("object_bbox")
    depth = 0
    depth_clean_runs = 0
    for run in isolation_runs:
        if not clean(run) or run.get("object_bbox") != reference_bbox:
            break
        depth = int(run["pad"])
        depth_clean_runs += 1

    translation_pad = min(depth, max_translation_pad)
    translation_runs = [run_window(dx, dy, translation_pad) for dx, dy in translation_shifts]
    all_runs = isolation_runs + translation_runs

    def agreement(runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
        usable = [run for run in runs if run["usable"]]
        containing = [run for run in usable if run["contains_object"]]
        boxes = sorted({tuple(run["object_bbox"]) for run in containing})
        spread = (
            [max(bbox[i] for bbox in boxes) - min(bbox[i] for bbox in boxes) for i in range(4)]
            if boxes
            else [0, 0, 0, 0]
        )
        return {
            "pad": translation_pad,
            "run_count": len(runs),
            "usable_count": len(usable),
            "containing_count": len(containing),
            "distinct_object_bboxes": len(boxes),
            "spread_px": spread,
            "max_group_count": max((run["group_count"] for run in usable), default=0),
            "min_ring_uniformity": min((run["ring_uniformity"] for run in usable), default=1.0),
            "runs_losing_object": sum(1 for run in usable if not run["contains_object"]),
        }

    threshold_runs = []
    for candidate in thresholds:
        measured = measure_ink_region(
            image,
            base_box,
            threshold=candidate,
            band_break_rows=band_break_rows,
            block_break_cols=block_break_cols,
        )
        threshold_runs.append(
            {
                "threshold": candidate,
                "object_bbox": measured["object_bbox"],
                "object_band_count": measured["object_band_count"],
                "interior_ink_pixels": measured["interior_ink_pixels"],
                "object_touches_boundary": measured["object_touches_boundary"],
            }
        )
    threshold_bboxes = {
        tuple(run["object_bbox"]) for run in threshold_runs if run.get("object_bbox") is not None
    }
    threshold_spread = 0
    if len(threshold_bboxes) > 1:
        boxes = sorted(threshold_bboxes)
        threshold_spread = max(
            max(bbox[i] for bbox in boxes) - min(bbox[i] for bbox in boxes) for i in range(4)
        )

    return {
        "box": base_box,
        "threshold": threshold,
        "pads": [int(pad) for pad in pads],
        "translation_shifts": [[int(dx), int(dy)] for dx, dy in translation_shifts],
        "max_translation_pad": int(max_translation_pad),
        "isolation_runs": isolation_runs,
        "translation_runs": translation_runs,
        "threshold_runs": threshold_runs,
        "isolation_depth_px": int(depth),
        "isolation_clean_run_count": depth_clean_runs,
        "isolation_run_count": len(isolation_runs),
        "translation": agreement(translation_runs),
        "threshold_spread_px": threshold_spread,
        "window_run_count": len(all_runs),
    }


def grade_object(
    measurement: dict[str, Any],
    profile: dict[str, Any],
    *,
    declared_line_count: int | None = None,
    threshold_spread_allowance_px: int = 2,
    min_isolation_depth_px: int = MIN_ISOLATION_DEPTH_PX,
    min_translation_containing_runs: int = 4,
) -> dict[str, Any]:
    """Grade one declared object into MEASURABLE / ADVISORY / NOT_MEASURABLE with reasons."""

    blocking: list[str] = []
    advisory: list[str] = []

    if measurement["object_bbox"] is None or measurement["object_ink_pixels"] == 0:
        blocking.append("no_ink_in_window")
    if measurement["object_touches_boundary"]:
        blocking.append("object_escapes_window:" + "+".join(measurement["object_boundary_sides"]))
    if measurement["interior_ink_fraction"] > MAX_INTERIOR_INK_FRACTION:
        blocking.append(f"interior_saturated={measurement['interior_ink_fraction']}")
    if (
        measurement["object_bbox"] is not None
        and measurement["object_height"] > measurement["object_width"]
    ):
        # A text object is at least as wide as it is tall. Taller than wide means the window latched
        # onto a vertical rule, an icon stem or a sliver of an escaping neighbour, not the text.
        blocking.append(
            f"not_text_shaped=w{measurement['object_width']}<h{measurement['object_height']}"
        )
    if (
        declared_line_count is not None
        and measurement["object_band_count"] != declared_line_count
    ):
        blocking.append(
            f"object_band_count={measurement['object_band_count']}"
            f"!=declared_line_count={declared_line_count}"
        )
    widest_line = max((line["blocks"] for line in measurement["object_lines"]), default=0)
    if widest_line > 1:
        # One declared text run leaves one ink mass per line. A line that splits into several means
        # the window also holds an icon, a rule or a neighbouring label, so the width is not the
        # declared object's width.
        blocking.append(f"multi_block_line={widest_line}")

    if profile["isolation_depth_px"] < min_isolation_depth_px:
        blocking.append(f"insufficient_isolation_depth={profile['isolation_depth_px']}px")

    translation = profile["translation"]
    if translation["containing_count"] < min_translation_containing_runs:
        blocking.append(
            "insufficient_translation_evidence="
            f"{translation['containing_count']}/{translation['run_count']}"
        )
    elif translation["distinct_object_bboxes"] > 1:
        blocking.append(f"seed_unstable:spread_px={translation['spread_px']}")

    if profile["threshold_spread_px"] > threshold_spread_allowance_px:
        advisory.append(f"threshold_sensitive_px={profile['threshold_spread_px']}")

    if blocking:
        status = STATUS_NOT_MEASURABLE
    elif advisory:
        status = STATUS_ADVISORY
    else:
        status = STATUS_MEASURABLE

    lines = measurement["object_lines"]
    if measurement["object_band_count"] > 1 and all(line["blocks"] == 1 for line in lines):
        wrap = STATUS_NOT_MEASURABLE if blocking else STATUS_MEASURABLE
    elif measurement["object_band_count"] <= 1:
        wrap = "NOT_APPLICABLE_SINGLE_LINE"
    else:
        wrap = STATUS_NOT_MEASURABLE

    return {
        "status": status,
        "reasons": blocking + advisory,
        "blocking_reasons": blocking,
        "advisory_reasons": advisory,
        "wrap_grade": wrap,
        "object_bbox": measurement["object_bbox"],
        "object_width": measurement["object_width"],
        "object_height": measurement["object_height"],
        "object_band_count": measurement["object_band_count"],
        "object_line_extents": [
            {"top": line["top"], "bottom": line["bottom"], "left": line["left"], "right": line["right"]}
            for line in lines
        ],
        "group_count": measurement["group_count"],
        "ring_uniformity": measurement["ring_uniformity"],
        "isolation_depth_px": profile["isolation_depth_px"],
        "translation": translation,
        "threshold_spread_px": profile["threshold_spread_px"],
    }


def enumerate_region_objects(
    image: Image.Image,
    box: Sequence[float],
    *,
    threshold: int = DEFAULT_LUMA_THRESHOLD,
    band_break_rows: int = BAND_BREAK_ROWS,
    block_break_cols: int = BLOCK_BREAK_COLS,
) -> list[dict[str, Any]]:
    """List the ink blocks inside a declared region as candidate objects.

    This exists so a family's object membership can come from the pixels instead of from a
    hand-typed list. It is the same row/column decomposition ``measure_ink_region`` already
    performs, and it decides nothing about content: the declared region is expected to cover text
    only, and every candidate still has to pass the isolation axes in ``grade_object``. Blocks that
    are not text fail those axes and drop out, which is where the claim is earned.
    """

    measured = measure_ink_region(
        image,
        box,
        threshold=threshold,
        band_break_rows=band_break_rows,
        block_break_cols=block_break_cols,
    )
    candidates: list[dict[str, Any]] = []
    for band_index, band in enumerate(measured["bands"]):
        for block_index, block in enumerate(band["blocks"]):
            candidates.append(
                {
                    "object_id": f"band{band_index + 1}_block{block_index + 1}",
                    "bbox_source_px": [
                        block["left"],
                        band["top"],
                        block["width"],
                        band["height"],
                    ],
                    "band_index": band_index,
                    "block_index": block_index,
                    "blocks_in_band": len(band["blocks"]),
                    "neighbours_in_band": len(band["blocks"]) - 1,
                    "ink_pixels": block["ink_pixels"],
                }
            )
    return candidates
