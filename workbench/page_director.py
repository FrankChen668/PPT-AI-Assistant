from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


DEFAULT_RULE: dict[str, Any] = {
    "page_type": "default_consulting",
    "keywords": (),
    "pattern_id": "default_consulting_board",
    "archetype": "conclusion-first evidence board",
    "composition": "用结论先行的标题、原文支撑内容和清晰层次组织页面。",
    "must_answer_question": "这页希望决策者在 10 秒内记住什么判断？",
    "avoid_repetition_with": [],
}

GOLDEN_ASSET_INDEX = Path(__file__).resolve().parents[1] / "my-ppt-skill" / "ppt-ai-core" / "templates" / "golden_assets_index.json"


def load_golden_asset_index() -> dict[str, Any]:
    payload = json.loads(GOLDEN_ASSET_INDEX.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("assets"), list) or not isinstance(payload.get("icons"), list):
        raise ValueError("golden_assets_index.json must contain assets and icons arrays.")
    return payload


def select_golden_reference(relationship: str) -> dict[str, Any]:
    for asset in load_golden_asset_index()["assets"]:
        if isinstance(asset, dict) and relationship in asset.get("relationships", []):
            return asset
    raise ValueError(f"No golden layout reference for relationship: {relationship}")


def select_golden_icons(relationship: str) -> list[dict[str, Any]]:
    return [
        icon for icon in load_golden_asset_index()["icons"]
        if isinstance(icon, dict) and relationship in icon.get("relationships", [])
    ]


def _golden_relationship(text: str, page_type_hint: str, selected_archetype: str) -> str:
    page_type = page_type_hint.lower()
    semantic = f"{text} {selected_archetype}".lower()
    if page_type == "cover" or any(term in semantic for term in ("封面", "cover page")):
        return "cover"
    if "comparison" in page_type or any(term in semantic for term in ("对比", "比较", "差异", "左右对照", "comparison")):
        return "comparison"
    if any(term in semantic for term in ("流程", "时间线", "里程碑", "步骤", "process", "timeline")):
        return "process"
    if any(term in semantic for term in ("架构", "分层", "层级", "体系", "组织", "hierarchy", "architecture")):
        return "hierarchy"
    return "data"

PAGE_RULES: list[dict[str, Any]] = [
    {
        "page_type": "capability_core_map",
        "keywords": (
            "价值链合规",
            "能力核心",
            "核心能力",
            "能力图",
            "转向",
            "不是系统",
            "一套能力",
            "可运行",
            "合规追溯能力",
            "能力体系",
        ),
        "pattern_id": "capability_core_map",
        "archetype": "capability core map with supporting domains",
        "composition": "用中心与周边分组组织原文已给对象，用连线表达原文已有支撑关系。",
        "must_answer_question": "中心与周边的层次及原文已有关系是否清楚？",
        "avoid_repetition_with": ["pressure_to_upgrade", "proof_chain_map"],
    },
    {
        "page_type": "pressure_to_upgrade",
        "keywords": ("外部规则", "市场压力", "内部响应", "能力升级", "外部压力", "内部能力升级"),
        "pattern_id": "pressure_to_upgrade",
        "archetype": "left-pressure right-upgrade transformation map",
        "composition": "用左右分区和单向连接表达原文已有的转化关系。",
        "must_answer_question": "左右分区及原文已有的转化方向是否清楚？",
        "avoid_repetition_with": ["capability_core_map", "governance_columns"],
    },
    {
        "page_type": "proof_chain_map",
        "keywords": ("UFLPA", "证明链", "上游材料", "成品", "可审计", "强迫劳动"),
        "pattern_id": "proof_chain_map",
        "archetype": "proof-chain penetration map",
        "composition": "按原文已给对象与顺序绘制相连节点，连接含义以原文为依据。",
        "must_answer_question": "节点、顺序和连接是否准确表达原文已有关系？",
        "avoid_repetition_with": ["lifecycle_extension_flow", "comparison_decision_matrix"],
    },
    {
        "page_type": "lifecycle_extension_flow",
        "keywords": ("关键原材料", "碳足迹", "延伸", "欧洲方向", "强迫劳动"),
        "pattern_id": "lifecycle_extension_flow",
        "archetype": "lifecycle extension flow",
        "composition": "按原文已给范围与顺序组织分区和连接。",
        "must_answer_question": "分区边界和阅读顺序是否与原文一致？",
        "avoid_repetition_with": ["proof_chain_map", "governance_columns"],
    },
    {
        "page_type": "governance_columns",
        "keywords": ("SEIA 101", "ISO 22095", "可验证", "可审计", "可管理", "标准"),
        "pattern_id": "governance_columns",
        "archetype": "governance columns board",
        "composition": "用多列对齐结构组织原文内容，列数和标题均以原文信息为依据。",
        "must_answer_question": "列间分组和阅读顺序是否清楚表达原文内容？",
        "avoid_repetition_with": ["pressure_to_upgrade", "responsibility_swimlane"],
    },
    {
        "page_type": "dual_business_traceability_map",
        "keywords": ("双业务", "储能", "动力", "单一产品链路", "不能采用单一", "多业务"),
        "pattern_id": "dual_business_traceability_map",
        "archetype": "dual-business traceability map",
        "composition": "用并列区域和清晰连接组织原文已有对象与关系。",
        "must_answer_question": "并列区域及原文已有的共性与差异是否清楚？",
        "avoid_repetition_with": ["comparison_decision_matrix", "governance_columns"],
    },
    {
        "page_type": "data_integration_evidence",
        "keywords": ("三流", "物料流", "合同流", "资金流", "证据", "证据文件", "勾稽", "证明链"),
        "pattern_id": "three_flow_evidence_chain",
        "archetype": "three-flow evidence cross-check map",
        "composition": "用相连分组组织原文明示的对象与校验关系，分组和连线均以原文为依据。",
        "must_answer_question": "分组与连线是否准确表达原文已有的校验关系？",
        "avoid_repetition_with": ["proof_chain_map", "supplier_penetration_chain"],
    },
    {
        "page_type": "supplier_penetration",
        "keywords": ("T1", "T2", "TN", "供应商", "供应链", "穿透", "填报", "整改", "评分", "采购推动"),
        "pattern_id": "supplier_penetration_chain",
        "archetype": "supplier hierarchy with source-backed cross-layer actions",
        "composition": "只按原文明示的供应商层级端点和跨层动作组织页面。",
        "must_answer_question": "原文明示的供应商层级端点之间发生了哪些跨层动作？",
        "avoid_repetition_with": ["responsibility_swimlane", "three_flow_evidence_chain"],
    },
    {
        "page_type": "organization_responsibility",
        "keywords": ("组织", "职责", "责任", "谁发起", "谁提供", "谁审核", "谁授权", "协同机制", "部门"),
        "pattern_id": "responsibility_swimlane",
        "archetype": "swimlane responsibility map",
        "composition": "用责任泳道或矩阵对齐原文已有角色与动作，交接连线以原文为依据。",
        "must_answer_question": "泳道或矩阵是否清楚表达原文已有角色与动作的对应关系？",
        "avoid_repetition_with": ["governance_columns", "comparison_decision_matrix"],
    },
    {
        "page_type": "business_process",
        "keywords": ("流程", "链路", "端到端", "触发", "处理", "输出", "闭环"),
        "pattern_id": "business_process_flow",
        "archetype": "horizontal process with optional swimlanes",
        "composition": "用横向节点和方向连接表达原文已有流程，节点及分组以原文为依据。",
        "must_answer_question": "节点顺序与连接方向是否准确表达原文已有流程？",
        "avoid_repetition_with": ["roadmap_lane_milestones"],
    },
    {
        "page_type": "comparison_decision",
        "keywords": ("对比", "不同", "区别", "不等于", "A/B/C", "评价维度", "质量追溯", "合规追溯"),
        "pattern_id": "comparison_decision_matrix",
        "archetype": "comparison matrix with emphasized recommendation column",
        "composition": "用矩阵对齐原文已有对象和比较维度，通过视觉层次呈现原文已有差异。",
        "must_answer_question": "矩阵行列与视觉层次是否清楚表达原文已有比较？",
        "avoid_repetition_with": ["capability_core_map", "dual_business_traceability_map"],
    },
    {
        "page_type": "capability_loop_summary",
        "keywords": ("可审查", "可协同", "可扩展", "可运营", "总结", "承接下章", "长期运行"),
        "pattern_id": "capability_loop_summary",
        "archetype": "four-capability loop with bottom transition bar",
        "composition": "用中心与环形分组组织原文内容，连接和底部说明以原文为依据。",
        "must_answer_question": "中心、环形分组与阅读顺序是否清楚表达原文已有关系？",
        "avoid_repetition_with": ["capability_core_map"],
    },
    {
        "page_type": "architecture_layered",
        "keywords": ("架构", "平台", "系统", "数据底座", "接口", "治理"),
        "pattern_id": "layered_architecture",
        "archetype": "layered architecture map",
        "composition": "按原文已有分层与边界组织页面，用连接表达原文已有关系。",
        "must_answer_question": "层次、边界与连接是否准确表达原文内容？",
        "avoid_repetition_with": ["business_process_flow"],
    },
    {
        "page_type": "roadmap_execution",
        "keywords": ("路线图", "阶段", "里程碑", "计划", "交付"),
        "pattern_id": "roadmap_lane_milestones",
        "archetype": "lane roadmap with milestones",
        "composition": "按原文已有阶段和节点组织泳道与时间顺序。",
        "must_answer_question": "阶段位置和阅读顺序是否与原文一致？",
        "avoid_repetition_with": ["business_process_flow"],
    },
    {
        "page_type": "risk_governance",
        "keywords": ("风险", "应对", "治理", "责任机制", "升级"),
        "pattern_id": "risk_control_owner_matrix",
        "archetype": "risk-control-owner matrix",
        "composition": "用矩阵对齐原文已给事项、动作和责任关系。",
        "must_answer_question": "矩阵中的对应关系是否与原文一致？",
        "avoid_repetition_with": ["governance_columns"],
    },
]

CIRCLE_RULES: list[dict[str, Any]] = [
    {
        "circle_role": "component",
        "page_type": "dashboard_ring_component",
        "keywords": ("管理驾驶舱", "轻量驾驶舱", "数据看板", "仪表盘", "任务指标", "文件指标", "供应商指标", "风险指标", "数据指标", "完成率", "齐套率", "环形 KPI", "KPI 环", "donut"),
        "pattern_id": "dashboard_ring_component",
        "archetype": "dashboard_ring_component",
        "composition": "dashboard_ring_component",
        "intent": "Use panels as the primary structure. Use source metrics for any local ring components, with labels and values from the source.",
        "anti_patterns": ["full-page circular hero", "turning the dashboard into a mechanism loop", "decorative ring charts"],
    },
    {
        "circle_role": "loop",
        "page_type": "capability_loop_circle",
        "keywords": ("四能力闭环图", "围绕中心", "箭头形成闭环", "闭环图", "闭环", "长期能力", "长期运行", "可审查", "可协同", "可扩展", "可运营", "承接下一章"),
        "pattern_id": "capability_loop_circle",
        "archetype": "capability_loop_circle",
        "composition": "capability_loop_circle",
        "intent": "Use a center with an outer circular path. Group only source items and show only source-supported connections.",
        "anti_patterns": ["fixed phase roadmap", "one-way process chain", "equal disconnected cards"],
    },
    {
        "circle_role": "core",
        "page_type": "capability_core_circle",
        "keywords": ("四象限能力图", "中心圆", "四周", "能力建设", "体系咨询", "平台建设", "供应链导入", "运营支持", "统一能力核心", "一套能力"),
        "pattern_id": "capability_core_circle",
        "archetype": "capability_core_circle",
        "composition": "capability_core_circle",
        "intent": "Use one filled center circle with surrounding source groups and source-supported connectors.",
        "anti_patterns": ["chronology", "workflow steps", "operational closure", "decorative center circle"],
    },
]

NO_CIRCLE_TERMS = ("不要优先做圆", "不要做圆", "不要使用圆", "不要圆形", "不是圆形", "非圆形")
REJECTION_GROUPS: tuple[tuple[str, ...], ...] = (
    ("对比", "比较", "矩阵"),
    ("左侧", "右侧", "外部压力", "内部能力升级", "业务响应", "一方向转化"),
    ("流程链", "一方向", "阶段", "路线图"),
    ("泳道", "职责", "责任矩阵", "RACI"),
)

EXPLICIT_LAYOUTS: tuple[tuple[str, str], ...] = (
    ("四象限矩阵", "four-quadrant matrix"),
    ("四象限", "four-quadrant matrix"),
    ("对比矩阵", "comparison matrix with emphasized recommendation column"),
    ("矩阵", "matrix board"),
    ("泳道图", "swimlane responsibility map"),
    ("泳道", "swimlane responsibility map"),
    ("闭环图", "loop diagram"),
)


EXPLICIT_INTENT_RULES: tuple[dict[str, Any], ...] = (
    {
        "page_type": "cover",
        "terms": ("封面", "标题页"),
        "pattern_id": "explicit_cover_statement",
        "archetype": "report cover with dominant statement and restrained support line",
        "composition": "Create a formal report cover with a dominant source title and restrained source support text. Use a clean background structure, not equal cards.",
        "must_answer_question": "这页是否一眼就是正式汇报封面，而不是内容流程页？",
        "avoid_repetition_with": ["business_process_flow", "default_consulting_board", "equal_card_grid"],
    },
    {
        "page_type": "timeline_execution",
        "terms": ("时间线", "路线时间线"),
        "pattern_id": "explicit_timeline",
        "archetype": "horizontal timeline with staged milestones",
        "composition": "Use a timeline as the main structure. Use only source stages, order, and labels. Avoid disconnected equal cards.",
        "must_answer_question": "这页是否清楚表达原文已有阶段的顺序和推进节奏？",
        "avoid_repetition_with": ["business_process_flow", "equal_card_grid"],
    },
    {
        "page_type": "number_focus",
        "terms": ("数字重点页", "大数字", "突出数字", "突出三个数字", "关键数字"),
        "pattern_id": "explicit_number_focus",
        "archetype": "dominant big-number evidence page",
        "composition": "Use source numbers as the main visual evidence with clear size hierarchy. Select labels and supporting text from the source. Avoid ordinary three-column card layouts.",
        "must_answer_question": "这页是否先让人记住原文关键数字，而不是看到普通三列卡片？",
        "avoid_repetition_with": ["equal_card_grid", "default_consulting_board"],
    },
)

FORBIDDEN_THREE_COLUMN_TERMS = (
    "不要三列卡片",
    "不要普通三列卡片",
    "不要三列",
    "不要三栏卡片",
    "不要卡片",
)


def _norm(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


DECLARED_STRUCTURE_NEGATIONS = ("不要", "禁止", "不得")
# Only the proven declaration form counts: the marker, a colon, and a quoted value naming the
# structure. A bare colon-delimited span is indistinguishable from prose (a colour instruction,
# a note inside the on-screen copy) and must not be guessed into the page's authoritative fields.
DECLARED_STRUCTURE_LINE = re.compile(
    r"(?P<prefix>[^\n。]*?)主视觉结构[：:]\s*[“\"](?P<value>[^”\"\n]+)[”\"]"
)
# A colon after the marker means the user tried to declare a structure. If nothing was accepted,
# the page silently loses the repair, so the attempt itself is recorded.
DECLARED_STRUCTURE_ATTEMPT = re.compile(r"主视觉结构[：:]")

# Source outline layout families, carried by the existing declared-structure field.
OUTLINE_LAYOUTS = {
    "A": "分层架构图与说明表",
    "B": "功能四块清单与页眉功能编码",
    "C": "勾稽收束图与一页结论",
}
OUTLINE_LAYOUT_TYPES = {
    OUTLINE_LAYOUTS["A"]: ("architecture_layered", "layered_architecture"),
    OUTLINE_LAYOUTS["B"]: ("function_checklist", "function_checklist"),
    OUTLINE_LAYOUTS["C"]: ("reconciliation_summary", "reconciliation_summary"),
}
OUTLINE_SEMANTIC_TYPES = {
    OUTLINE_LAYOUTS["B"]: "capability-map",
    OUTLINE_LAYOUTS["C"]: "summary",
}


def explicit_main_structure(text: str) -> str:
    """Read a user-declared page structure without letting nearby business keywords decide."""
    declared: list[str] = []
    for match in DECLARED_STRUCTURE_LINE.finditer(str(text or "")):
        if any(term in match.group("prefix") for term in DECLARED_STRUCTURE_NEGATIONS):
            continue
        value = match.group("value").strip()
        if any(term in value for term in DECLARED_STRUCTURE_NEGATIONS):
            continue
        declared.append(value)
    distinct = list(dict.fromkeys(declared))
    if len(distinct) != 1:
        # Absent or ambiguous: the page keeps the existing path instead of a guessed structure.
        return ""
    return distinct[0]


def _find_explicit_layout(text: str) -> tuple[str, str]:
    for label, archetype in EXPLICIT_LAYOUTS:
        if label in text:
            return label, archetype
    return "", ""


def _find_explicit_intent(text: str) -> dict[str, Any] | None:
    for rule in EXPLICIT_INTENT_RULES:
        hits = [term for term in rule["terms"] if term in text]
        if hits:
            item = dict(rule)
            item["hits"] = hits
            return item
    return None


def _detect_forbidden_layout_terms(text: str) -> list[str]:
    if any(term in text for term in FORBIDDEN_THREE_COLUMN_TERMS):
        return ["three-column cards"]
    return []


def _score_rule(rule: dict[str, Any], text: str) -> tuple[int, list[str]]:
    hits = [str(term) for term in rule["keywords"] if str(term) in text]
    return len(hits), hits


ACTION_TERMS = (
    "登录",
    "访问",
    "上传",
    "填报",
    "提交",
    "下发",
    "回传",
    "汇总",
    "审核",
    "整改",
    "退回",
    "复核",
    "关闭",
    "触发",
    "处理",
    "输出",
    "授权",
    "发布",
)
SEQUENCE_TERMS = (
    "先",
    "再",
    "随后",
    "然后",
    "之后",
    "通过后",
    "不通过",
    "触发后",
    "下发",
    "回传",
    "退回",
    "→",
    "->",
)
CAPABILITY_MODEL_TERMS = (
    "能力核心",
    "核心能力",
    "能力图",
    "不是系统",
    "一套能力",
    "合规追溯能力",
    "能力体系",
)
ARCHITECTURE_EVIDENCE_TERMS = ("架构", "分层", "数据底座", "接口", "系统边界", "层级", "节点")


def _matched_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    return [term for term in terms if term in text]


def _hierarchy_endpoints(text: str) -> list[str]:
    endpoints = {
        item.upper()
        for item in re.findall(r"(?<![A-Za-z0-9])T(?:\d+|N)(?![A-Za-z0-9])", text, flags=re.I)
    }
    for term in ("源头", "上游", "下游"):
        if term in text:
            endpoints.add(term)
    return sorted(endpoints)


def _has_actor_action_endpoint(value: str) -> bool:
    return bool(
        re.search(
            r"(?:项目组|供应商|销售|供应链|质量|IT|财务|关务|业务|部门|T(?:\d+|N))"
            r"[^。；;，,\n]{0,12}"
            r"(?:登录|访问|上传|填报|提交|下发|回传|汇总|审核|整改|退回|复核|关闭|触发|处理|输出|授权|发布)",
            value,
            flags=re.I,
        )
    )


def _has_from_to_action_endpoints(text: str) -> bool:
    for start, end in re.findall(r"从([^。；;，,\n]{1,48})到([^。；;，,\n]{1,48})", text):
        if _has_actor_action_endpoint(start) and _has_actor_action_endpoint(end):
            return True
    return False


def _supplier_contract(text: str) -> tuple[str, list[str], str]:
    endpoints = _hierarchy_endpoints(text)
    action_labels: list[str] = []
    for action in ("下发", "汇总", "回传", "上传", "提交", "审核", "退回", "整改", "流转", "传递"):
        if action not in text:
            continue
        label = "任务下发" if action == "下发" and "任务" in text else action
        if label not in action_labels:
            action_labels.append(label)
    endpoint_text = "、".join(endpoints)
    action_text = "、".join(action_labels)
    composition = f"按原文明示的层级端点（{endpoint_text}）组织结构，只呈现原文明示的跨层动作：{action_text}。"
    proof_objects = [f"层级端点：{endpoint_text}", f"跨层动作：{action_text}"]
    must_answer = f"{endpoint_text} 之间明示的 {action_text} 关系如何发生？"
    return composition, proof_objects, must_answer


def _supports_supplier_penetration(text: str) -> tuple[bool, list[str]]:
    endpoints = _hierarchy_endpoints(text)
    actions = _matched_terms(text, ACTION_TERMS)
    cross_layer_actions = [
        term
        for term in ("下发", "回传", "汇总", "上传", "提交", "审核", "退回", "流转", "传递")
        if term in text
    ]
    supported = len(endpoints) >= 2 and bool(cross_layer_actions)
    return supported, [*endpoints, *cross_layer_actions, *actions]


def _supports_process(text: str) -> tuple[bool, list[str]]:
    actions = _matched_terms(text, ACTION_TERMS)
    relations = _matched_terms(text, SEQUENCE_TERMS)
    if _has_from_to_action_endpoints(text):
        relations.append("从…到动作端点")
    return len(set(actions)) >= 2 and bool(relations), [*actions, *relations]


def _supports_responsibility(text: str) -> tuple[bool, list[str]]:
    bindings = re.findall(r"谁(?:发起|提供|提交|审核|授权|推动|负责|关闭)", text)
    explicit_bindings = re.findall(
        r"(?:项目组|供应商|销售|供应链|质量|IT|财务|关务|业务|部门)"
        r"[^。；;，,\n]{0,12}(?:发起|提供|提交|审核|授权|推动|负责|关闭)",
        text,
        flags=re.I,
    )
    evidence = [*bindings, *explicit_bindings]
    return bool(evidence), evidence


def _time_anchors(text: str) -> list[str]:
    dates = re.findall(r"\d{1,2}月\d{1,2}日", text)
    stages = re.findall(r"(?:第[一二三四五六七八九十\d]+阶段|阶段[一二三四五六七八九十\d]+)", text)
    return list(dict.fromkeys([*dates, *stages]))


def _supports_roadmap(text: str) -> tuple[bool, list[str]]:
    anchors = _time_anchors(text)
    relations = _matched_terms(text, SEQUENCE_TERMS)
    explicit_request = "路线图" in text and (
        "三阶段" in text
        or "按阶段" in text
        or bool(re.search(r"[二三四五六七八九十\d]+个?阶段", text))
    )
    evidence = [*anchors, *relations]
    if explicit_request:
        evidence.append("explicit_multi_stage_roadmap")
    return explicit_request or (len(anchors) >= 2 and bool(relations)), evidence


def _relationship_evidence(
    page_type: str,
    text: str,
    keyword_hits: list[str],
) -> tuple[bool, list[str]]:
    if page_type == "capability_core_map":
        evidence = _matched_terms(text, CAPABILITY_MODEL_TERMS)
        return bool(evidence), evidence
    if page_type == "supplier_penetration":
        return _supports_supplier_penetration(text)
    if page_type == "organization_responsibility":
        return _supports_responsibility(text)
    if page_type == "business_process":
        return _supports_process(text)
    if page_type == "roadmap_execution":
        return _supports_roadmap(text)
    if page_type == "architecture_layered":
        evidence = _matched_terms(text, ARCHITECTURE_EVIDENCE_TERMS)
        return bool(evidence), evidence
    if page_type == "risk_governance":
        actions = _matched_terms(text, ("应对", "控制", "处置", "升级"))
        owners = _matched_terms(text, ("责任", "负责人", "owner", "Owner"))
        return bool(actions and owners), [*actions, *owners]
    return True, keyword_hits


def _has_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _circle_rejection_hits(text: str) -> list[str]:
    if _has_any(text, NO_CIRCLE_TERMS):
        return ["explicit_no_circle"]
    hits: list[str] = []
    for group in REJECTION_GROUPS:
        group_hits = [term for term in group if term in text]
        if len(group_hits) >= 2:
            hits.extend(group_hits)
    return hits


def _circle_decision(text: str) -> dict[str, Any]:
    rejection_hits = _circle_rejection_hits(text)
    if rejection_hits:
        return {"circle_role": "none", "rule": None, "hits": [], "rejection_hits": rejection_hits}
    scored: list[tuple[int, int, dict[str, Any], list[str]]] = []
    for index, rule in enumerate(CIRCLE_RULES):
        score, hits = _score_rule(rule, text)
        scored.append((score, -index, rule, hits))
    scored.sort(reverse=True)
    score, _index, rule, hits = scored[0]
    if score < 2:
        return {"circle_role": "none", "rule": None, "hits": [], "rejection_hits": []}
    return {"circle_role": str(rule["circle_role"]), "rule": rule, "hits": hits, "rejection_hits": []}


def _best_rule(text: str) -> tuple[dict[str, Any], list[str], float]:
    scored: list[tuple[int, int, dict[str, Any], list[str]]] = []
    for index, rule in enumerate(PAGE_RULES):
        score, keyword_hits = _score_rule(rule, text)
        supported, evidence = _relationship_evidence(str(rule["page_type"]), text, keyword_hits)
        if not supported:
            score = 0
            evidence = []
        scored.append((score, -index, rule, evidence))
    scored.sort(reverse=True)
    score, _index, rule, hits = scored[0]
    if score == 0:
        return DEFAULT_RULE, [], 0.2
    return rule, hits, min(0.95, 0.45 + score * 0.12)


def _user_constraints(text: str, explicit_layout: str) -> dict[str, Any]:
    return {
        "explicit_layout": explicit_layout,
        "must_preserve_screen_copy": "必须使用" in text or "上屏内容" in text or "页面文案" in text,
        "free_design_requested": "自由设计" in text or "不要套模板" in text,
        "forbidden_layout_terms": [
            label
            for label, _archetype in EXPLICIT_LAYOUTS
            if label in text and (f"不要做成{label}" in text or f"不要用{label}" in text)
        ],
    }


def direct_page(
    *, title: str, prompt: str, mode: str, visual_intent: str = "", page_type_hint: str = ""
) -> dict[str, Any]:
    text = _norm(f"{title}\n{prompt}")
    rule, hits, confidence = _best_rule(text)
    explicit_layout, explicit_archetype = _find_explicit_layout(_norm(prompt))
    explicit_intent = _find_explicit_intent(text)
    declared_structure = explicit_main_structure(prompt) or explicit_main_structure(visual_intent)
    if declared_structure:
        # A structure the user names for the page body outranks any catalog inference.
        explicit_layout = declared_structure
    constraints = _user_constraints(text, explicit_layout)
    forbidden_layout_terms = _detect_forbidden_layout_terms(text)
    if forbidden_layout_terms:
        constraints["forbidden_layout_terms"] = sorted(
            set(list(constraints.get("forbidden_layout_terms") or []) + forbidden_layout_terms)
        )
    circle = _circle_decision(text)

    page_type = str(rule["page_type"])
    selected_archetype = str(rule["archetype"])
    pattern_id = str(rule["pattern_id"])
    composition_intent = str(rule["composition"])
    composition_grammar = composition_intent
    must_answer_question = str(rule.get("must_answer_question") or DEFAULT_RULE["must_answer_question"])
    # Catalog roles describe layout; only source extraction may populate business objects.
    proof_objects: list[str] = []
    avoid_repetition_with = list(rule.get("avoid_repetition_with") or [])
    conflicts: list[str] = []

    if explicit_intent:
        page_type = str(explicit_intent["page_type"])
        selected_archetype = str(explicit_intent["archetype"])
        pattern_id = str(explicit_intent["pattern_id"])
        composition_intent = str(explicit_intent["composition"])
        composition_grammar = composition_intent
        hits = list(explicit_intent["hits"])
        confidence = 0.92
        must_answer_question = str(explicit_intent["must_answer_question"])
        avoid_repetition_with = list(explicit_intent["avoid_repetition_with"])
        if str(rule["page_type"]) != page_type:
            conflicts.append(f"user_explicit_intent_overrode_{rule['page_type']}")
        if explicit_archetype and explicit_archetype != selected_archetype:
            conflicts.append(f"user_explicit_intent_overrode_explicit_layout_{explicit_layout}")
    elif explicit_archetype and explicit_archetype != selected_archetype:
        selected_archetype = explicit_archetype
        conflicts.append(f"user_explicit_layout_overrode_{page_type}")
        if circle["rule"]:
            conflicts.append(f"user_explicit_layout_blocked_circle_{explicit_layout}")
    elif circle["rule"]:
        circle_rule = circle["rule"]
        page_type = str(circle_rule["page_type"])
        selected_archetype = str(circle_rule["archetype"])
        pattern_id = str(circle_rule["pattern_id"])
        composition_intent = str(circle_rule["intent"])
        composition_grammar = str(circle_rule["composition"])
        hits = list(circle["hits"])
        confidence = min(0.95, 0.58 + len(hits) * 0.08)
        must_answer_question = "该圆形语法是否承载了明确业务判断，而非装饰？"
        avoid_repetition_with = ["default_consulting_board", "comparison_decision_matrix"]

    if page_type == "supplier_penetration":
        composition_intent, proof_objects, must_answer_question = _supplier_contract(text)
        composition_grammar = composition_intent

    if declared_structure:
        # The user's own words name the composition, so they outrank inferred layout advice.
        # Keep the page type and any source-extracted objects while replacing layout advice.
        selected_archetype = declared_structure
        composition_intent = declared_structure
        composition_grammar = declared_structure
        if declared_structure in OUTLINE_LAYOUT_TYPES:
            page_type, pattern_id = OUTLINE_LAYOUT_TYPES[declared_structure]
        circle = {**circle, "rule": None, "circle_role": "none"}
        conflicts.append(f"user_declared_structure_overrode_{rule['page_type']}")
    elif DECLARED_STRUCTURE_ATTEMPT.search(str(prompt or "")):
        # The page asked for a structure in a form this rule does not accept. Record it instead of
        # falling back silently, so the lost repair stays attributable.
        conflicts.append("declared_structure_form_not_accepted")

    anti_patterns = ["generic business slide", "equal card grid by default", "prompt text on canvas"]
    if circle["rule"]:
        anti_patterns += list(circle["rule"]["anti_patterns"])
    if "three-column cards" in constraints.get("forbidden_layout_terms", []):
        anti_patterns += ["three-column cards", "ordinary equal card layout"]
    golden_relationship = _golden_relationship(text, page_type_hint, selected_archetype)
    golden_asset = select_golden_reference(golden_relationship)
    return {
        "circle_role": circle["circle_role"],
        "page_type_decision": {
            "page_type": page_type,
            "confidence": confidence,
            "evidence_terms": hits,
            "circle_role": circle["circle_role"],
            "circle_rejection_terms": circle["rejection_hits"],
            "mode": mode,
            "explicit_layout": explicit_layout,
            "user_constraints": constraints,
            "conflicts": conflicts,
        },
        "selected_archetype": selected_archetype,
        "visual_archetype": selected_archetype,
        "composition_intent": composition_intent,
        "hierarchy_strategy": "Primary: action-title judgment; Secondary: visual structure; Tertiary: concise evidence labels.",
        "rhythm_role": page_type,
        "variation_rule": "Avoid repeating the same archetype on adjacent pages when mode is prompt_deck or document_deck.",
        "argument_pattern": pattern_id,
        "golden_reference": {
            "relationship": golden_relationship,
            "asset_id": golden_asset["id"],
        },
        "proof_objects": proof_objects,
        "page_prompt_pattern": {
            "pattern_id": pattern_id,
            "conclusion_formula": "Use a judgment sentence that states the business implication.",
            "block_structure": ["action title", selected_archetype, "takeaway"],
            "composition_cues": [composition_intent],
            "anti_patterns": anti_patterns,
        },
        "visual_contract_patch": {
            "focal_point": selected_archetype,
            "primary_read_path": ["action title", "main visual structure", "takeaway"],
            "composition_grammar": composition_grammar,
            "template_inheritance": "free design; director provides page grammar only",
            "anti_patterns": anti_patterns,
            "critic_checks": [
                "page type is visible in the main structure",
                "user hard constraints are preserved",
                "no title clipping",
                "no visual rhythm repeat beyond two adjacent pages",
            ],
            "recommended_diagram_grammar": selected_archetype,
            "must_answer_question": must_answer_question,
            "avoid_repetition_with": avoid_repetition_with,
        },
    }
