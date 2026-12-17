from __future__ import annotations

import json
import re
from typing import Any, Callable, Sequence

from workbench.generation import call_model_generate_with_fallback, sanitize_generation_error_message
from workbench.generation_settings import GenerationConfig, load_generation_config
from workbench.page_director import OUTLINE_LAYOUTS, explicit_main_structure
from workbench.project_writer import split_explicit_pages

GenerateText = Callable[[str, GenerationConfig], str]
LoadConfig = Callable[[], GenerationConfig]

_ROOT_KEYS = {"deck_thesis", "slides"}
# 单一权威（AB-01）：claim/evidence 类规划字段（claims / acceptance_criteria /
# source_refs / claim_boundary）以本模块 schema 为唯一权威；tender 实验轨字段已隔离。
CLAIM_BOUNDARY_VALUES = ("confirmed", "assumption", "inference", "open")
_SLIDE_KEYS = {
    "id",
    "title",
    "narrative_intent",
    "claims",
    "claim_boundary",
    "acceptance_criteria",
    "visual_intent",
    "content",
    "source_refs",
}
_CONTENT_KEYS = {"headline", "body", "statement", "support"}
_FUNCTION_PREFIX = re.compile(r"^(【\s*\d{1,2}(?:\.\d+)+\s*】|\d{1,2}(?:\.\d+)+)(?![\d.])")
_PAGE_PREFIX = re.compile(r"^P\d+[：:\s、.-]*", re.I)
_SOURCE_PAGE_ROW = re.compile(r"^\s*\|\s*\**★?\s*(P\d+)\**\s*\|\s*([^|]+)\|", re.I)
_SOURCE_LAYOUT = re.compile(r"^([ABC])\s*版式\s*[：:]\s*(P\d+)\b", re.I)
_SPECIFIC_LAYOUT_RE = re.compile(
    r"<svg|viewbox|\b[xywh]\s*=|\b\d+\s*px\b|坐标|两列|三列|多列|卡片布局|具体版式|模板布局",
    re.I,
)
_EXPANSIVE_ASSERTION_PATTERNS = (
    (
        "certainty",
        re.compile(
            r"(?:确保|保证)"
            r"(?P<target>[^，。；！？\n]{0,20}(?:成功|结果|成效))"
        ),
    ),
    (
        "risk_reduction",
        re.compile(
            r"(?:降低|减少|规避|消除|避免)"
            r"(?P<target>[^，。；！？\n]{0,16}(?:风险|隐患|不确定性|损失|成本))"
        ),
    ),
    (
        "scaled_or_successful_outcome",
        re.compile(
            r"(?:实现|达成|形成)"
            r"(?P<target>[^，。；！？\n]{0,16}"
            r"(?:规模化(?:运营|应用|推广)?|全面覆盖|全量覆盖|推广成功|业务成效|"
            r"确定性(?:的)?(?:结果|成效)))"
        ),
    ),
)
_NON_ASSERTIVE_PREFIX_RE = re.compile(
    r"(?:如何|能否|是否|目标(?:是|为)?|计划|拟|建议|探索|评估|研究|待验证|"
    r"希望|力争|尝试|如果|若|假如|条件下|前提下)"
)
_NON_ASSERTIVE_SUFFIX_RE = re.compile(
    r"^(?:的)?(?:路径|方法|策略|方案|可行性|条件|前提|问题|目标|建议|评估|假设)"
)
_NEGATED_ASSERTION_RE = re.compile(r"(?:不|并不|不能|无法|未能|不承诺)$")
_ASSERTION_TEXT_RE = re.compile(r"[\W_]+", re.UNICODE)
_ASSERTION_CLAUSE_RE = re.compile(r"[。；！？\n]+")

# 第四类形态：完成态断言（画布把某个动作写成“已经完成”）。#158 的出口守卫观测用它。
# 它不并入 _EXPANSIVE_ASSERTION_PATTERNS：那份判定集合是规划校验的既有合同，扩进去会把原本
# 可接受的规划响应判成 unsupported 并落进 fallback，属用户可见行为变更（Slice A 明确禁止）。
COMPLETION_STATE_ASSERTION_KIND = "completion_state"
# 抽取口径的两条通用规则只作用于下面这份 guard-only pattern（规划的判定集合取不到它），且都不看
# 具体样本：
#   ① 动词后的完成体助词「了」是体标记，不是结果态宾语的一部分。不剥掉它，抽取出来的 target 会以
#      「了」开头，而依据侧同一结果态不会这么写，单向包含匹配必然对不上（#158 A2 的 a 类过报）。
#      只剥「了」不剥「过」：完成/落地/交付 之后接「过」时「过」也可能是「过渡/过去」这类词首字，
#      剥了会把宾语切坏，收益不抵风险，保留为已知边界。
#   ② 结果态宾语是体词性短语，排版分隔符（冒号、流程箭头、空白）不属于它。不排除的话整条流程行会被
#      当成一个断言吞掉（#158 A2 的 c 类过报）。
COMPLETION_STATE_ASSERTION_PATTERN: tuple[str, re.Pattern[str]] = (
    COMPLETION_STATE_ASSERTION_KIND,
    re.compile(
        r"(?<![不未有])(?:完成|实现|达成|落地|交付|结项|收官)了?"
        r"(?P<target>[^\s:：→，。；！？\n]{2,16})"
    ),
)
RESULT_STATE_ASSERTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    *_EXPANSIVE_ASSERTION_PATTERNS,
    COMPLETION_STATE_ASSERTION_PATTERN,
)
# #158 观测口径的情态前缀扩展：需/须/应/要/将 之后写“完成 X”读的是安排或要求，不是已经发生
# （#158 A2 的 b 类过报）。刻意不并进 _NON_ASSERTIVE_PREFIX_RE：那张表同时服务规划校验，并进去会把
# 原本 fallback 的规划响应判成可接受，属用户可见行为变更，归 Owner 决定；本 Gate 用真实入口
# `plan_rough_deck_content` 的配对语料差分把“并进去”这一支的差值量出来交回主控，不在这里替 Owner 定。
OBSERVATION_NON_ASSERTIVE_PREFIX_RE = re.compile(r"(?:需|须|应|要|将)")


def should_plan_rough_deck(payload: dict[str, Any]) -> bool:
    if str(payload.get("deck_type") or "single").strip() != "multi":
        return False
    try:
        page_count = int(payload.get("page_count") or 1)
    except (TypeError, ValueError):
        return False
    if page_count <= 1:
        return False
    if payload.get("source_inputs") and not str(payload.get("source_grounded_context") or "").strip():
        return False
    if payload.get("slides"):
        return False
    if payload.get("existing_blueprint") is True:
        return False
    prompt = str(payload.get("raw_prompt") or payload.get("prompt") or "").strip()
    if not prompt or split_explicit_pages(prompt):
        return False
    return True



def build_content_planning_prompt(
    source_text: str,
    page_count: int,
    user_request: str = "",
    *,
    source_ids: Sequence[str] = (),
) -> str:
    request = str(user_request or "").strip()
    known_ids = tuple(
        dict.fromkeys(
            str(item or "").strip() for item in source_ids if str(item or "").strip()
        )
    )
    source_ref_rule = (
        "逐页来源：下面列出的可引用来源编号与源材料中的材料块一一对应。\n"
        f"可引用来源编号：{'、'.join(known_ids)}\n"
        "source_refs 只填上述来源编号，选与本页主张直接相关的块；材料不足以支撑本页主张时留空数组，"
        "并在 content 写明待补充。不得发明编号，也不得用无关块凑来源。\n\n"
        if known_ids
        else ""
    )
    source_ref_field = '"source_refs": ["来源编号"]' if known_ids else '"source_refs": []'
    input_section = (
        f"用户任务要求（仅作为页数、范围、顺序和重点等规划约束，不是事实来源；显式页序要求必须遵守，未指定部分保留规划自由）：\n"
        f"{request}\n\n源材料（唯一事实依据）：\n{source_text.strip()}"
        if request
        else f"用户原始输入：\n{source_text.strip()}"
    )
    fact_source = "源材料" if request else "用户原始输入"
    return f"""你是整套 PPT 的内容规划者。请把用户提供的一段粗糙材料规划成恰好 {page_count} 页，输出单个 JSON 对象，不要输出 Markdown。

目标：形成一句话核心观点和连续的 Takeaway Spine。每页只回答一个问题，使用判断型标题；先给一个核心结论，再给用户材料中的支撑内容和对受众的含义。允许合并、压缩、调整顺序和删除重复内容，不要机械套用“背景、现状、问题、方案、价值、计划、风险、总结”。

事实边界：只允许重组、压缩和改写{fact_source}。不允许添加{fact_source}中不存在的事实、数字、客户、法规要求或项目结果。材料不足时降低信息量或写“待补充”，不得虚构内容凑页数。

结论强度不得高于原文。只有原文明确表达了同等强度的结果时，才能保留“确保/保证某项结果”“降低某类风险或成本”“实现规模化、全面覆盖或推广成功”“形成确定性业务成效”等结论。原文如果只是目标、计划、建议、问题、评估、条件、可能性或待验证假设，输出必须保留这些限定语，或省略该结论；不得把它改写成已经发生、必然发生或具有确定因果关系的结果。不要机械屏蔽词语：原文明示的结论可以正常保留，否定句、问题句和路径描述也要按原意保留。

内容规划与视觉布局分开。visual_intent 只说明需要表达的业务关系和信息主次，不得指定模板、卡片、坐标、SVG、具体版式或画布参数。
沿用明确指定的来源页码和标题功能编码，例如【1.2.1】。保持架构关系、功能清单或对比、勾稽收束各自要表达的信息结构。

证据边界：每页必须对 claims[0] 标注 claim_boundary，对照用户原文四选一：confirmed 指原文明确陈述的事实或已发生结果；assumption 指原文作为前提或假设提出、尚未证实的内容；inference 指由原文推导但原文未直接陈述的判断；open 指原文未覆盖或无法判断出身。不确定时选 open，不得臆造。

{source_ref_rule}JSON 结构必须严格为：
{{
  "deck_thesis": "一句话核心观点",
  "slides": [
    {{
      "id": 1,
      "title": "判断型标题",
      "narrative_intent": "本页在整套论证中的作用",
      "claims": ["唯一核心结论", "可选辅助判断"],
      "claim_boundary": "confirmed | assumption | inference | open",
      "acceptance_criteria": ["读者看完应形成的判断"],
      "visual_intent": "核心判断、支撑事实、业务含义之间的关系和主次",
      "content": {{
        "headline": "适合上屏的标题",
        "body": "仅来自用户材料的支撑内容",
        "support": "对受众的含义，材料不足可写待补充"
      }},
      {source_ref_field}
    }}
  ]
}}

硬约束：slides 数量必须等于 {page_count}；id 从 1 连续递增；claims[0] 是本页唯一核心结论，claims[1:] 只能是辅助判断；claim_boundary 只能取 confirmed/assumption/inference/open 四个枚举值之一，标注对象是 claims[0]；不得输出空页；不得加入其他字段。

{input_section}
"""


def _parse_json_response(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.I | re.S)
    if fenced:
        text = fenced.group(1).strip()
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("content planning response root must be an object")
    return payload


def _non_empty_text(value: object, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} must be non-empty")
    return text


def _string_list(value: object, field: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of strings")
    items = [item.strip() for item in value if item.strip()]
    if not allow_empty and not items:
        raise ValueError(f"{field} must not be empty")
    return items


def _normalize_claim_boundary(value: object) -> tuple[str, bool]:
    """Return (boundary, defaulted): 非法或缺失归一为 open 并计入 defaulted 计数（AB-03）。"""
    text = str(value or "").strip().lower()
    if text in CLAIM_BOUNDARY_VALUES:
        return text, False
    return "open", True


def _is_non_assertive_context(
    clause: str,
    start: int,
    end: int,
    extra_non_assertive_prefix: re.Pattern[str] | None = None,
) -> bool:
    prefix = re.split(r"[，,:：；;]", clause[:start])[-1]
    suffix = clause[end:]
    return bool(
        _NON_ASSERTIVE_PREFIX_RE.search(prefix)
        or (extra_non_assertive_prefix is not None and extra_non_assertive_prefix.search(prefix))
        or _NON_ASSERTIVE_SUFFIX_RE.search(suffix)
        or _NEGATED_ASSERTION_RE.search(prefix[-4:])
    )


def _normalize_assertion_target(value: str) -> str:
    return _ASSERTION_TEXT_RE.sub("", str(value or "").lower())


def _same_assertion_target(left: str, right: str) -> bool:
    left_text = _normalize_assertion_target(left)
    right_text = _normalize_assertion_target(right)
    if not left_text or not right_text:
        return False
    return left_text in right_text


def _expansive_assertions(
    text: str,
    patterns: tuple[tuple[str, re.Pattern[str]], ...] = _EXPANSIVE_ASSERTION_PATTERNS,
    extra_non_assertive_prefix: re.Pattern[str] | None = None,
) -> list[tuple[str, str]]:
    assertions: list[tuple[str, str]] = []
    for clause in _ASSERTION_CLAUSE_RE.split(text):
        for kind, pattern in patterns:
            for match in pattern.finditer(clause):
                if not _is_non_assertive_context(clause, match.start(), match.end(), extra_non_assertive_prefix):
                    assertions.append((kind, match.group("target")))
    return assertions


def result_state_assertions(text: str) -> list[tuple[str, str]]:
    """既有 (kind, target) 抽取家族的完成态视角，供出口守卫观测复用，不另建抽取器。

    与规划校验共用同一份 `_expansive_assertions`，只是把抽取范围（`RESULT_STATE_ASSERTION_PATTERNS`）
    和观测口径的情态前缀扩展（`OBSERVATION_NON_ASSERTIVE_PREFIX_RE`）作为参数传进来；规划侧走默认值，
    拿不到这两项。
    """
    return _expansive_assertions(
        text, RESULT_STATE_ASSERTION_PATTERNS, OBSERVATION_NON_ASSERTIVE_PREFIX_RE
    )


def result_state_assertions_by_clause(text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """同一抽取入口（`_expansive_assertions` + 同一 patterns）的子句视角，只多带子句原文。

    供 #158 Slice A 的只读观测记录命中所在子句，不另建抽取器；规划校验不使用它。
    与 `result_state_assertions()` 的逐条等价由观测用例锁住。
    """
    return [
        (clause, _expansive_assertions(clause, RESULT_STATE_ASSERTION_PATTERNS, OBSERVATION_NON_ASSERTIVE_PREFIX_RE))
        for clause in _ASSERTION_CLAUSE_RE.split(text)
    ]


def assertion_target_matches(candidate: str, supported: str) -> bool:
    """沿用家族自己的 target 归一与包含判定，避免观测口径和规划口径各说各话。"""
    return _same_assertion_target(candidate, supported)


def _validate_source_grounded_conclusions(
    source_text: str,
    conclusion_fields: list[tuple[str, str]],
) -> None:
    supported = _expansive_assertions(source_text)
    for field, text in conclusion_fields:
        for kind, target in _expansive_assertions(text):
            if any(
                source_kind == kind
                and _same_assertion_target(target, source_target)
                for source_kind, source_target in supported
            ):
                continue
            raise ValueError(f"{field} contains unsupported expansive conclusion: {kind}")


def _outline_source_entries(source_text: str) -> list[tuple[str, str, str, str]]:
    layouts: dict[str, str] = {}
    entries = []
    for line in source_text.splitlines():
        heading = line.lstrip("# ").strip(" *")
        layout = _SOURCE_LAYOUT.match(heading) if line.startswith("#") else None
        if layout:
            family, page = layout.groups()
            layouts[page.upper()] = OUTLINE_LAYOUTS[family.upper()]
        row = _SOURCE_PAGE_ROW.match(line)
        if not row and not line.startswith("#"):
            continue
        page, title = row.groups() if row else ("", heading)
        title = title.strip(" *")
        prefix = _FUNCTION_PREFIX.match(title)
        code = prefix.group(1) if prefix else ""
        title = _FUNCTION_PREFIX.sub("", title).lstrip(" ：:、.-")
        anchor = re.split(r"[：:｜（(]", title, maxsplit=1)[0]
        if not page and not code:
            continue
        structure = layouts.get(page.upper(), "")
        if not structure and row:
            if code:
                structure = OUTLINE_LAYOUTS["B"]
            elif "勾稽" in title and "勾稽" in line[row.end():]:
                structure = OUTLINE_LAYOUTS["C"]
            elif "架构图" in line[row.end():] or "三层图" in line[row.end():]:
                structure = OUTLINE_LAYOUTS["A"]
        if code or structure:
            entries.append((page.upper(), anchor, code, structure))
    return list(dict.fromkeys(entries))


def _validate_planning_payload(
    payload: dict[str, Any],
    page_count: int,
    source_text: str,
    *,
    allowed_source_ids: Sequence[str] = (),
) -> dict[str, Any]:
    allowed_ids = {str(item).strip() for item in allowed_source_ids if str(item).strip()}
    extra_root_keys = set(payload) - _ROOT_KEYS
    if extra_root_keys:
        raise ValueError(f"unexpected content planning root keys: {sorted(extra_root_keys)}")
    deck_thesis = _non_empty_text(payload.get("deck_thesis"), "deck_thesis")
    raw_slides = payload.get("slides")
    if not isinstance(raw_slides, list) or len(raw_slides) != page_count:
        raise ValueError("content planning slide count does not match the requested page count")

    conclusion_fields = [("deck_thesis", deck_thesis)]
    slides: list[dict[str, Any]] = []
    source_entries = _outline_source_entries(source_text)
    claim_boundary_defaulted_count = 0
    for expected_id, raw_slide in enumerate(raw_slides, start=1):
        if not isinstance(raw_slide, dict):
            raise ValueError(f"slide {expected_id} must be an object")
        extra_slide_keys = set(raw_slide) - _SLIDE_KEYS
        if extra_slide_keys:
            raise ValueError(f"slide {expected_id} has unexpected keys: {sorted(extra_slide_keys)}")
        if raw_slide.get("id") != expected_id:
            raise ValueError("content planning slide ids must be continuous and start at 1")

        title = _non_empty_text(raw_slide.get("title"), f"slides[{expected_id}].title")
        narrative_intent = _non_empty_text(
            raw_slide.get("narrative_intent"),
            f"slides[{expected_id}].narrative_intent",
        )
        claims = _string_list(raw_slide.get("claims"), f"slides[{expected_id}].claims")
        claim_boundary, boundary_defaulted = _normalize_claim_boundary(raw_slide.get("claim_boundary"))
        if boundary_defaulted:
            claim_boundary_defaulted_count += 1
        acceptance_criteria = _string_list(
            raw_slide.get("acceptance_criteria"),
            f"slides[{expected_id}].acceptance_criteria",
        )
        visual_intent = _non_empty_text(
            raw_slide.get("visual_intent"),
            f"slides[{expected_id}].visual_intent",
        )
        if _SPECIFIC_LAYOUT_RE.search(visual_intent):
            raise ValueError(f"slides[{expected_id}].visual_intent contains specific layout instructions")
        cited_refs = _string_list(
            raw_slide.get("source_refs"),
            f"slides[{expected_id}].source_refs",
            allow_empty=True,
        )
        if allowed_ids:
            unknown_refs = [ref for ref in cited_refs if ref not in allowed_ids]
            if unknown_refs:
                raise ValueError(
                    f"slides[{expected_id}].source_refs contains unknown source id"
                )
        # 无来源清单时没有可回源的编号，模型给出的引用一律不采信（直接文本合同不变）。
        source_refs: list[str] = list(cited_refs) if allowed_ids else []
        content = raw_slide.get("content")
        if not isinstance(content, dict):
            raise ValueError(f"slides[{expected_id}].content must be an object")
        extra_content_keys = set(content) - _CONTENT_KEYS
        if extra_content_keys:
            raise ValueError(
                f"slides[{expected_id}].content has unexpected keys: {sorted(extra_content_keys)}"
            )
        if not all(isinstance(value, str) for value in content.values()):
            raise ValueError(f"slides[{expected_id}].content values must be strings")
        normalized_content = {
            key: str(content.get(key) or "").strip()
            for key in ("headline", "body", "statement", "support")
            if str(content.get(key) or "").strip()
        }
        page = _PAGE_PREFIX.match(_FUNCTION_PREFIX.sub("", title).lstrip())
        page_id = re.match(r"P\d+", page.group(), re.I).group().upper() if page else ""
        title_text = _PAGE_PREFIX.sub("", _FUNCTION_PREFIX.sub("", title).lstrip())
        matches = [
            (code, structure) for source_page, anchor, code, structure in source_entries
            if (source_page == page_id if source_page and page_id else len(anchor) >= 4 and title_text.startswith(anchor))
        ]
        if len(set(matches)) == 1:
            code, structure = matches[0]
            if code:
                for key in ("title", "headline"):
                    value = title if key == "title" else normalized_content.get(key, title)
                    if not _FUNCTION_PREFIX.match(_PAGE_PREFIX.sub("", value)):
                        value = f"{code}{value}" if code.startswith("【") else f"{code} {value}"
                    if key == "title":
                        title = value
                    else:
                        normalized_content[key] = value
            if structure and not explicit_main_structure(visual_intent):
                visual_intent = f"{visual_intent}\n主视觉结构：“{structure}”"
        conclusion_fields.append((f"slides[{expected_id}].title", title))
        conclusion_fields.extend(
            (f"slides[{expected_id}].content.{key}", value)
            for key, value in normalized_content.items()
        )
        conclusion_fields.append((f"slides[{expected_id}].claims[0]", claims[0]))
        body = normalized_content.get("body") or normalized_content.get("support") or claims[0]
        if not body:
            raise ValueError(f"slides[{expected_id}] must not be empty")
        slides.append(
            {
                "id": expected_id,
                "title": title,
                "body": body,
                "prompt": body,
                "narrative_intent": narrative_intent,
                "claims": claims,
                "claim_boundary": claim_boundary,
                "acceptance_criteria": acceptance_criteria,
                "visual_intent": visual_intent,
                "content": normalized_content,
                "source_refs": source_refs,
            }
        )
    _validate_source_grounded_conclusions(source_text, conclusion_fields)
    return {
        "status": "used",
        "deck_thesis": deck_thesis,
        "slides": slides,
        "reason": "",
        "claim_boundary_defaulted_count": claim_boundary_defaulted_count,
    }


def plan_rough_deck_content(
    payload: dict[str, Any],
    *,
    config: GenerationConfig | None = None,
    config_loader: LoadConfig | None = None,
    generate: GenerateText | None = None,
    failure_recorder: Callable[[dict], dict] | None = None,
) -> dict[str, Any]:
    if not should_plan_rough_deck(payload):
        return {"status": "bypass", "deck_thesis": "", "slides": [], "reason": "not_eligible"}

    raw_result = None
    source_text = user_request = ""
    failure_stage = "configuration"
    try:
        page_count = int(payload.get("page_count") or 1)
        effective_config = config or (config_loader() if config_loader else load_generation_config())
        if not effective_config.configured():
            raise ValueError("generation provider is not configured")
        generator = generate or call_model_generate_with_fallback
        source_grounded_context = str(payload.get("source_grounded_context") or "").strip()
        user_request = str(payload.get("raw_prompt") or payload.get("prompt") or "").strip()
        source_text = source_grounded_context or user_request
        raw_source_ids = payload.get("source_grounded_ids")
        source_ids = (
            tuple(
                dict.fromkeys(
                    str(item or "").strip()
                    for item in raw_source_ids
                    if str(item or "").strip()
                )
            )
            if isinstance(raw_source_ids, (list, tuple))
            else ()
        )
        failure_stage = "model"
        raw_result = generator(
            build_content_planning_prompt(
                source_text,
                page_count,
                user_request=user_request if source_grounded_context else "",
                source_ids=source_ids,
            ),
            effective_config,
        )
        failure_stage = "parse"
        parsed_result = _parse_json_response(raw_result)
        failure_stage = "validation"
        return _validate_planning_payload(
            parsed_result,
            page_count,
            source_text,
            allowed_source_ids=source_ids,
        )
    except Exception as exc:
        result = {
            "status": "fallback",
            "deck_thesis": "",
            "slides": [],
            "reason": sanitize_generation_error_message(exc),
        }
        if failure_recorder is not None:
            result["failure_diagnostic"] = failure_recorder({
                "stage": failure_stage,
                "reason": sanitize_generation_error_message(exc),
                "raw_response": raw_result,
                "source_text": source_text,
                "user_request": user_request,
            })
        return result
