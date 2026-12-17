from __future__ import annotations

import hashlib
import html
import math
import re
from dataclasses import dataclass, field
from xml.parsers import expat


class SvgDirectEditError(ValueError):
    def __init__(self, message: str, code: str = "svg_edit_invalid") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class SvgElement:
    target_id: str
    tag: str
    attrs: dict[str, str]
    start: int
    start_tag_end: int
    content_start: int
    content_end: int
    self_closing: bool
    parent_id: str | None
    child_ids: list[str] = field(default_factory=list)
    has_misc_child: bool = False


_TEXT_TAGS = {"text", "tspan"}
_SHAPE_TAGS = {"rect", "circle", "ellipse", "line", "polygon", "path"}
_EDIT_TAGS = _TEXT_TAGS | _SHAPE_TAGS | {"g"}
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_TRANSLATE = re.compile(rf"\s*translate\(\s*({_NUMBER})(?:[\s,]+({_NUMBER}))?\s*\)\s*", re.IGNORECASE)
_TARGET_ID = re.compile(r"^e\d+(?:-\d+)*$")
_ATTR_TRANSFORM = re.compile(rb'''(?<![\w:.-])transform\s*=\s*(["'])(.*?)\1''', re.DOTALL)


def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].split(":")[-1].lower()


def _tag_end(svg: bytes, start: int) -> int:
    quote = 0
    for index in range(start, len(svg)):
        byte = svg[index]
        if quote:
            if byte == quote:
                quote = 0
        elif byte in (34, 39):
            quote = byte
        elif byte == 62:
            return index + 1
    raise SvgDirectEditError("SVG 标签没有正常结束。", "svg_invalid_xml")


def _reject_external_reference(value: str) -> bool:
    if re.search(r"javascript\s*:", value, re.IGNORECASE):
        return True
    return bool(re.search(r"url\s*\(\s*['\"]?(?!#)", value, re.IGNORECASE))


def parse_svg(svg: bytes) -> dict[str, SvgElement]:
    try:
        svg.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SvgDirectEditError("只支持 UTF-8 SVG 的直接编辑。", "svg_encoding_unsupported") from exc
    declaration = re.match(rb"\s*<\?xml\b[^>]*\bencoding\s*=\s*(['\"])(.*?)\1", svg, re.IGNORECASE)
    if declaration and declaration.group(2).decode("ascii", "ignore").lower().replace("_", "-") not in {"utf-8", "utf8"}:
        raise SvgDirectEditError("只支持 UTF-8 SVG 的直接编辑。", "svg_encoding_unsupported")

    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    elements: dict[str, SvgElement] = {}
    stack: list[dict] = []
    roots = 0

    def reject_unsafe(message: str) -> None:
        raise SvgDirectEditError(message, "svg_unsafe_content")

    def start_element(name: str, attributes: dict[str, str]) -> None:
        nonlocal roots
        if stack:
            parent = stack[-1]
            index = parent["next_child"]
            parent["next_child"] += 1
            target_id = f"{parent['target_id']}-{index}" if parent["target_id"] != "root" else f"e{index}"
            parent_id = parent["target_id"]
            parent["child_ids"].append(target_id)
        else:
            roots += 1
            if roots != 1 or _local_name(name) != "svg":
                raise SvgDirectEditError("SVG 根节点不合法。", "svg_invalid_xml")
            target_id = "root"
            parent_id = None

        for attr_name, value in attributes.items():
            local = _local_name(attr_name)
            if local.startswith("on"):
                reject_unsafe("含脚本事件的 SVG 暂不支持直接编辑。")
            if local == "href" and value.strip() and not value.strip().startswith("#"):
                reject_unsafe("含外部链接的 SVG 暂不支持直接编辑。")
            if local == "base" and value.strip() and not value.strip().startswith("#"):
                reject_unsafe("含外部地址的 SVG 暂不支持直接编辑。")
            if _reject_external_reference(value):
                reject_unsafe("含外部资源或脚本地址的 SVG 暂不支持直接编辑。")
        local_tag = _local_name(name)
        if local_tag in {"script", "foreignobject", "iframe", "object", "embed"}:
            reject_unsafe("含脚本或嵌入内容的 SVG 暂不支持直接编辑。")

        start = parser.CurrentByteIndex
        start_tag_end = _tag_end(svg, start)
        start_tag = svg[start:start_tag_end].rstrip()
        stack.append({
            "target_id": target_id,
            "tag": name,
            "attrs": dict(attributes),
            "start": start,
            "start_tag_end": start_tag_end,
            "self_closing": start_tag.endswith(b"/>"),
            "parent_id": parent_id,
            "child_ids": [],
            "next_child": 0,
            "has_misc_child": False,
        })

    def end_element(_name: str) -> None:
        frame = stack.pop()
        close_start = parser.CurrentByteIndex
        content_end = frame["start_tag_end"] if frame["self_closing"] else close_start
        elements[frame["target_id"]] = SvgElement(
            target_id=frame["target_id"],
            tag=frame["tag"],
            attrs=frame["attrs"],
            start=frame["start"],
            start_tag_end=frame["start_tag_end"],
            content_start=frame["start_tag_end"],
            content_end=content_end,
            self_closing=frame["self_closing"],
            parent_id=frame["parent_id"],
            child_ids=frame["child_ids"],
            has_misc_child=frame["has_misc_child"],
        )

    def mark_misc_child(*_args) -> None:
        if stack:
            stack[-1]["has_misc_child"] = True

    def character_data(data: str) -> None:
        if stack and _local_name(stack[-1]["tag"]) == "style" and _reject_external_reference(data):
            reject_unsafe("含外部资源或脚本地址的 SVG 暂不支持直接编辑。")

    def reject_doctype(*_args) -> None:
        reject_unsafe("含不支持的 XML 外部声明，暂不能直接编辑。")

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = character_data
    parser.CommentHandler = mark_misc_child
    parser.ProcessingInstructionHandler = reject_doctype
    parser.StartDoctypeDeclHandler = reject_doctype
    parser.ExternalEntityRefHandler = reject_doctype
    try:
        parser.Parse(svg, True)
    except SvgDirectEditError:
        raise
    except expat.ExpatError as exc:
        raise SvgDirectEditError("SVG 格式不正确，无法安全直改。", "svg_invalid_xml") from exc
    if roots != 1 or stack:
        raise SvgDirectEditError("SVG 根节点不完整。", "svg_invalid_xml")
    return elements


def _simple_translate(value: str) -> tuple[float, float] | None:
    if not value.strip():
        return 0.0, 0.0
    match = _TRANSLATE.fullmatch(value)
    if not match:
        return None
    x = float(match.group(1))
    y = float(match.group(2) or 0)
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


def _has_simple_ancestors(element: SvgElement, elements: dict[str, SvgElement]) -> bool:
    parent_id = element.parent_id
    while parent_id and parent_id != "root":
        parent = elements.get(parent_id)
        if parent is None:
            return False
        if _simple_translate(parent.attrs.get("transform", "")) is None or _has_complex_effects(parent):
            return False
        parent_id = parent.parent_id
    return True


def _has_complex_effects(element: SvgElement) -> bool:
    for name, value in element.attrs.items():
        if _local_name(name) in {"filter", "mask", "clip-path"}:
            return True
        if _local_name(name) == "style" and re.search(r"(?:filter|mask|clip-path)\s*:", value, re.IGNORECASE):
            return True
    return False


def _element_kind(element: SvgElement, elements: dict[str, SvgElement]) -> str | None:
    tag = _local_name(element.tag)
    if element.has_misc_child or _has_complex_effects(element) or not _has_simple_ancestors(element, elements):
        return None
    if _simple_translate(element.attrs.get("transform", "")) is None:
        return None
    if tag in _TEXT_TAGS and not element.child_ids and not element.self_closing:
        return "text"
    if tag in _SHAPE_TAGS and not element.child_ids:
        return "shape"
    if tag == "g" and element.child_ids:
        for child_id in element.child_ids:
            child = elements.get(child_id)
            if child is None or _element_kind(child, elements) not in {"text", "shape"}:
                return None
        return "group"
    return None


def editable_elements(svg: bytes) -> list[dict[str, str]]:
    elements = parse_svg(svg)
    result = []
    for element in sorted(elements.values(), key=lambda item: item.start):
        kind = _element_kind(element, elements)
        if kind:
            result.append({"target_id": element.target_id, "kind": kind, "tag": _local_name(element.tag)})
    return result


def svg_edit_state(svg: bytes) -> dict:
    elements = parse_svg(svg)
    result = []
    for element in sorted(elements.values(), key=lambda item: item.start):
        if element.target_id == "root":
            continue
        kind = _element_kind(element, elements)
        result.append({
            "target_id": element.target_id,
            "kind": kind or "unsupported",
            "tag": _local_name(element.tag),
            "editable": kind is not None,
        })
    return {"base_hash": hashlib.sha256(svg).hexdigest(), "elements": result}


def _format_number(value: float) -> str:
    rendered = f"{value:.6f}".rstrip("0").rstrip(".")
    return rendered if rendered not in {"", "-0"} else "0"


def _replace_transform(start_tag: bytes, value: str) -> bytes:
    match = _ATTR_TRANSFORM.search(start_tag)
    replacement = value.encode("ascii")
    if match:
        return start_tag[:match.start(2)] + replacement + start_tag[match.end(2):]
    insert_at = len(start_tag) - 2 if start_tag.rstrip().endswith(b"/>") else len(start_tag) - 1
    return start_tag[:insert_at] + b' transform="' + replacement + b'"' + start_tag[insert_at:]


def apply_svg_operations(svg: bytes, operations: list[dict]) -> bytes:
    elements = parse_svg(svg)
    editable = {item["target_id"]: item for item in editable_elements(svg)}
    if not isinstance(operations, list) or not operations or len(operations) > 16:
        raise SvgDirectEditError("请一次提交 1 到 16 项页面调整。", "svg_edit_invalid_operations")

    patches: list[tuple[int, int, bytes]] = []
    seen: set[tuple[str, str]] = set()
    for operation in operations:
        if not isinstance(operation, dict):
            raise SvgDirectEditError("页面调整格式不正确。", "svg_edit_invalid_operations")
        target_id = str(operation.get("target_id") or "")
        action = str(operation.get("type") or "")
        if not _TARGET_ID.fullmatch(target_id) or target_id not in editable:
            raise SvgDirectEditError("该元素暂不支持直接编辑。", "svg_element_unsupported")
        key = (target_id, action)
        if key in seen:
            raise SvgDirectEditError("同一元素不能重复提交相同调整。", "svg_edit_invalid_operations")
        seen.add(key)
        element = elements[target_id]
        kind = editable[target_id]["kind"]

        if action == "update_text":
            if kind != "text" or not isinstance(operation.get("text"), str):
                raise SvgDirectEditError("只有简单文字可以直接改字。", "svg_element_unsupported")
            text = operation["text"]
            if len(text) > 2000 or any(ord(char) < 32 and char not in "\t\n\r" for char in text):
                raise SvgDirectEditError("文字长度或内容超出安全范围。", "svg_text_invalid")
            try:
                encoded = html.escape(text, quote=False).encode("utf-8")
            except UnicodeEncodeError as exc:
                raise SvgDirectEditError("文字包含无效字符。", "svg_text_invalid") from exc
            if element.self_closing:
                raise SvgDirectEditError("空文字暂不支持直接改字。", "svg_element_unsupported")
            patches.append((element.content_start, element.content_end, encoded))
        elif action == "translate":
            if kind not in {"text", "shape", "group"}:
                raise SvgDirectEditError("该元素暂不支持平移。", "svg_element_unsupported")
            dx, dy = operation.get("dx"), operation.get("dy")
            if isinstance(dx, bool) or isinstance(dy, bool) or not isinstance(dx, (int, float)) or not isinstance(dy, (int, float)):
                raise SvgDirectEditError("移动距离格式不正确。", "svg_translation_invalid")
            dx, dy = float(dx), float(dy)
            if not math.isfinite(dx) or not math.isfinite(dy) or abs(dx) > 1280 or abs(dy) > 720:
                raise SvgDirectEditError("移动距离超出画布范围。", "svg_translation_invalid")
            previous = _simple_translate(element.attrs.get("transform", ""))
            if previous is None:
                raise SvgDirectEditError("复杂变换暂不支持直接编辑。", "svg_element_unsupported")
            x, y = previous[0] + dx, previous[1] + dy
            if abs(x) > 1280 or abs(y) > 720:
                raise SvgDirectEditError("元素位置超出画布安全范围。", "svg_translation_invalid")
            if dx == 0 and dy == 0:
                continue
            start_tag = svg[element.start:element.start_tag_end]
            updated = _replace_transform(start_tag, f"translate({_format_number(x)},{_format_number(y)})")
            patches.append((element.start, element.start_tag_end, updated))
        else:
            raise SvgDirectEditError("页面调整类型不支持。", "svg_edit_invalid_operations")

    ordered = sorted(patches, key=lambda item: item[0], reverse=True)
    previous_start = len(svg) + 1
    updated_svg = bytearray(svg)
    for start, end, replacement in ordered:
        if end > previous_start:
            raise SvgDirectEditError("页面调整目标重叠，请分开保存。", "svg_edit_invalid_operations")
        updated_svg[start:end] = replacement
        previous_start = start
    result = bytes(updated_svg)
    parse_svg(result)
    return result
