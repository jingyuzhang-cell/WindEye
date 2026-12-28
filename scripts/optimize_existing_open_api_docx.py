from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "调用API" / "开放API接口文档.docx"
TARGET = ROOT / "docs" / "调用API" / "开放API接口文档_优化版.docx"

BLUE = "2E74B5"
DARK = "1F2937"
GRAY = "667085"
HEADER_FILL = "D9E2F3"
CODE_FILL = "F6F8FA"
NOTE_FILL = "EEF4FB"
TABLE_WIDTH = 10440


def element_text(el):
    return "".join(el.itertext()).strip()


def font(run, size=10, bold=False, color=DARK, name="Calibri"):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:ascii"), name)
    fonts.set(qn("w:hAnsi"), name)
    fonts.set(qn("w:eastAsia"), "Microsoft YaHei")


def shade(cell, fill):
    pr = cell._tc.get_or_add_tcPr()
    shd = pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=90, start=120, bottom=90, end=120):
    pr = cell._tc.get_or_add_tcPr()
    mar = pr.first_child_found_in("w:tcMar")
    if mar is None:
        mar = OxmlElement("w:tcMar")
        pr.append(mar)
    for tag, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = mar.find(qn(f"w:{tag}"))
        if node is None:
            node = OxmlElement(f"w:{tag}")
            mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def geometry(table, widths):
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    total = sum(widths)
    pr = table._tbl.tblPr
    tw = pr.first_child_found_in("w:tblW")
    if tw is None:
        tw = OxmlElement("w:tblW")
        pr.append(tw)
    tw.set(qn("w:w"), str(total))
    tw.set(qn("w:type"), "dxa")
    ind = pr.first_child_found_in("w:tblInd")
    if ind is None:
        ind = OxmlElement("w:tblInd")
        pr.append(ind)
    ind.set(qn("w:w"), "0")
    ind.set(qn("w:type"), "dxa")
    grid = table._tbl.tblGrid
    for old in list(grid):
        grid.remove(old)
    for width in widths:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)
    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            width = widths[idx]
            tcw = cell._tc.get_or_add_tcPr().first_child_found_in("w:tcW")
            if tcw is None:
                tcw = OxmlElement("w:tcW")
                cell._tc.get_or_add_tcPr().append(tcw)
            tcw.set(qn("w:w"), str(width))
            tcw.set(qn("w:type"), "dxa")
            set_cell_margins(cell)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def repeat_header(row):
    pr = row._tr.get_or_add_trPr()
    flag = OxmlElement("w:tblHeader")
    flag.set(qn("w:val"), "true")
    pr.append(flag)


def para(doc, text, size=10, color=DARK, bold=False, after=5, before=0):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.15
    r = p.add_run(text)
    font(r, size=size, bold=bold, color=color)
    return p


def heading(doc, text, level=1):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16 if level == 1 else 10)
    p.paragraph_format.space_after = Pt(6 if level == 1 else 4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    font(r, size=16 if level == 1 else 12, bold=True, color=BLUE)
    return p


def table(doc, headers, rows, widths, size=8.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    repeat_header(t.rows[0])
    for idx, value in enumerate(headers):
        cell = t.rows[0].cells[idx]
        shade(cell, HEADER_FILL)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(str(value))
        font(r, size=size, bold=True, color=DARK)
    for row in rows:
        cells = t.add_row().cells
        for idx, value in enumerate(row):
            p = cells[idx].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.1
            r = p.add_run(str(value))
            font(r, size=size)
    geometry(t, widths)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def code(doc, value):
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, CODE_FILL)
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    lines = value.strip().splitlines()
    for idx, line in enumerate(lines):
        r = p.add_run(line)
        font(r, size=8.2, name="Consolas")
        if idx < len(lines) - 1:
            r.add_break()
    geometry(t, [TABLE_WIDTH])
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def note(doc, text):
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    cell = t.cell(0, 0)
    shade(cell, NOTE_FILL)
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run("说明：")
    font(r, size=9, bold=True, color=BLUE)
    r = p.add_run(text)
    font(r, size=9)
    geometry(t, [TABLE_WIDTH])
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def api_intro(doc, number, name, path, intro):
    heading(doc, f"{number}. {name}", 1)
    table(doc, ["项目", "内容"], [
        ("接口名称", name),
        ("HTTP 方法", "POST"),
        ("接口路径", path),
        ("接口简介", intro),
    ], [1900, 8540], size=9)


def api_fields_examples(doc, req_rows, resp_rows, request, response, req_note=None, resp_note=None):
    heading(doc, "请求字段", 2)
    table(doc, ["字段", "类型", "必填", "默认值", "说明"], req_rows,
          [1850, 1250, 900, 1550, 4890], size=8.2)
    if req_note:
        note(doc, req_note)
    heading(doc, "返回字段", 2)
    table(doc, ["字段", "类型", "说明"], resp_rows, [2400, 1500, 6540], size=8.4)
    if resp_note:
        note(doc, resp_note)
    heading(doc, "请求示例", 2)
    code(doc, request)
    heading(doc, "返回示例", 2)
    code(doc, response)


def add_new_sections(doc):
    api_intro(doc, "4", "知识图谱关键词检索与图扩展 API", "/api/v1/graph/search-all",
              "根据关键词检索主体、事件、特征或法规节点，并以命中节点为中心进行有限深度扩展。默认返回标准节点和关系；需要三元组时通过 outputFormat 指定。")
    api_fields_examples(doc,
        [
            ("query", "string", "是", "-", "检索关键词，不能为空"),
            ("layer", "string", "否", "all", "all/Subject/Event/Feature/Regulation"),
            ("depth", "integer", "否", "2", "扩展深度，1-5"),
            ("limit", "integer", "否", "1000", "单跳基础节点上限，1-1000"),
            ("type", "string", "否", "all", "节点类型过滤，如 COMPANY/PERSON/EVENT/Law"),
            ("nodeLimit", "integer", "否", "自动计算", "最终节点上限，1-5000"),
            ("edgeLimit", "integer", "否", "自动计算", "最终关系上限，1-10000"),
            ("relationWhitelist", "string[]", "否", "[]", "关系白名单；[\"*\"] 表示不限制"),
            ("layerWhitelist", "string[]", "否", "[]", "允许返回的图层"),
            ("includeCrossLayer", "boolean", "否", "true", "是否包含跨层关系"),
            ("includeProperties", "boolean", "否", "true", "是否返回节点和关系属性"),
            ("outputFormat", "string", "否", "subgraph", "subgraph/triples/both"),
            ("deduplicate", "boolean", "否", "true", "节点、关系和三元组去重"),
            ("responseMode", "string", "否", "full", "full/summary"),
            ("traversalMode", "string", "否", "bfs", "bfs/cascade"),
            ("prunePolicy", "string", "否", "degree_aware", "none/degree_aware/evidence_first"),
            ("maxExpandDegree", "integer", "否", "200", "高出度节点继续扩展的阈值"),
            ("keepHighDegreeNode", "boolean", "否", "true", "是否保留高出度节点本身"),
            ("includePruningSummary", "boolean", "否", "true", "是否返回剪枝摘要"),
        ],
        [
            ("success", "boolean", "业务是否成功"),
            ("traceId", "string", "链路追踪 ID"),
            ("matchedNodes", "Node[]", "直接命中的中心节点"),
            ("nodes", "Node[]", "扩展后的节点列表"),
            ("edges", "Edge[]", "扩展后的关系列表"),
            ("triples", "object[]", "当 outputFormat=triples/both 时返回"),
            ("summary", "object", "命中数、节点数、边数、深度、截断和剪枝信息"),
            ("warnings", "string[]", "降级、截断或耗时提示"),
        ],
        """{
  "query": "徐工集团工程机械股份有限公司",
  "layer": "all",
  "depth": 2,
  "limit": 1000,
  "type": "COMPANY",
  "outputFormat": "subgraph",
  "includeProperties": true,
  "traversalMode": "bfs",
  "prunePolicy": "degree_aware"
}""",
        """{
  "success": true,
  "traceId": "trc_abc123_graph_search",
  "matchedNodes": [{"id": "4:...:1083761", "labels": ["COMPANY", "Subject"], "properties": {"name": "徐工集团工程机械股份有限公司"}}],
  "nodes": [{"id": "4:...:1083761", "labels": ["COMPANY", "Subject"], "properties": {"name": "徐工集团工程机械股份有限公司"}}],
  "edges": [],
  "triples": [],
  "summary": {"matchedCount": 1, "nodeCount": 1, "edgeCount": 0, "requestedDepth": 2, "actualDepth": 2, "truncated": false},
  "warnings": []
}""",
        req_note="文档原默认值 depth=1、limit=50、outputFormat=both 已修正为当前代码默认值 2、1000、subgraph。",
        resp_note="outputFormat=subgraph 时应以 nodes/edges 为主要结果；避免同时依赖重复表达的 triples。")

    api_intro(doc, "5", "N 跳扩展子图 API", "/api/v1/graph/expand/{node_id}",
              "以指定图谱节点为中心扩展 N 跳关系网络，适用于节点详情页继续展开、穿透式查询和指定主体的关系补充。node_id 为路径参数。")
    api_fields_examples(doc,
        [
            ("node_id", "string(path)", "是", "-", "中心节点 ID，通常为 Neo4j elementId"),
            ("depth", "integer", "否", "2", "扩展深度，1-5"),
            ("limit", "integer", "否", "1000", "单跳基础节点上限，1-1000"),
            ("nodeLimit", "integer", "否", "自动计算", "最终节点上限，1-5000"),
            ("edgeLimit", "integer", "否", "自动计算", "最终关系上限，1-10000"),
            ("relationWhitelist", "string[]", "否", "[]", "关系白名单；[\"*\"] 表示不限制"),
            ("layerWhitelist", "string[]", "否", "[]", "Subject/Event/Feature/Regulation"),
            ("includeCrossLayer", "boolean", "否", "true", "是否包含跨层关系"),
            ("includeProperties", "boolean", "否", "true", "是否返回属性"),
            ("responseMode", "string", "否", "full", "full/summary"),
            ("traversalMode", "string", "否", "bfs", "bfs/cascade"),
            ("prunePolicy", "string", "否", "degree_aware", "none/degree_aware/evidence_first"),
            ("maxExpandDegree", "integer", "否", "200", "高出度扩展阈值"),
            ("keepHighDegreeNode", "boolean", "否", "true", "保留高出度节点本身"),
            ("includePruningSummary", "boolean", "否", "true", "返回剪枝摘要"),
            ("forceExpandHub", "boolean", "否", "false", "是否强制展开 Hub"),
            ("maxFanout", "integer", "否", "100", "强制展开 Hub 时最大邻居数，1-500"),
        ],
        [
            ("success", "boolean", "业务是否成功"),
            ("traceId", "string", "链路追踪 ID"),
            ("elapsedMs", "integer", "处理耗时，毫秒"),
            ("centerNode", "Node", "中心节点"),
            ("nodes", "Node[]", "扩展节点"),
            ("edges", "Edge[]", "扩展关系"),
            ("triples", "object[]", "由节点和边生成的三元组"),
            ("subgraph", "object", "包含计数、nodes、edges、triples 的标准子图"),
            ("summary", "object", "深度、数量、图层、截断和剪枝信息"),
            ("warnings", "string[]", "降级、截断或耗时提示"),
        ],
        """{
  "depth": 2,
  "limit": 1000,
  "nodeLimit": 1000,
  "edgeLimit": 4000,
  "relationWhitelist": [],
  "layerWhitelist": [],
  "includeCrossLayer": true,
  "includeProperties": true,
  "traversalMode": "bfs",
  "prunePolicy": "degree_aware"
}""",
        """{
  "success": true,
  "traceId": "trc_def456_graph_expand",
  "elapsedMs": 286,
  "centerNode": {"id": "4:...:1083761", "labels": ["COMPANY", "Subject"], "properties": {"name": "徐工集团工程机械股份有限公司"}},
  "nodes": [],
  "edges": [],
  "triples": [],
  "subgraph": {"nodeCount": 0, "edgeCount": 0, "tripleCount": 0, "nodes": [], "edges": [], "triples": []},
  "summary": {"centerNodeId": "4:...:1083761", "depth": 2, "truncated": false},
  "warnings": []
}""",
        req_note="文档原 limit=100 已修正为当前代码默认值 1000；GET 同路径仅作为兼容包装，正式调用建议使用 POST。",
        resp_note="nodes/edges 与 subgraph.nodes/subgraph.edges 为兼容性重复结构；调用方应固定使用其中一套。")

    api_intro(doc, "6", "风险主体群体发现 API", "/api/v1/public/governance/community-discovery",
              "面向简化调用的群体发现接口。调用方只需提供主体名称或主体 ID，服务端自动映射内部 seedNames/seedIds、maxHop 和社区算法参数。")
    api_fields_examples(doc,
        [
            ("subjectName", "string", "条件必填", "-", "主体名称；与 subjectId 至少填写一个"),
            ("subjectId", "string", "条件必填", "-", "图谱节点 ID，优先级高于 subjectName"),
            ("depth", "integer", "否", "3", "分析深度，1-5"),
            ("responseMode", "string", "否", "summary", "summary/full"),
        ],
        [
            ("success", "boolean", "业务是否成功"),
            ("traceId", "string", "链路追踪 ID"),
            ("data.subject", "object", "主体 id/name/type"),
            ("data.targetCommunity", "object", "目标群体 ID、名称、规模、风险分和风险等级"),
            ("data.keyMembers", "object[]", "关键成员，包含 role=core/bridge/member"),
            ("data.graph", "object", "仅 full 模式返回图数据"),
            ("data.communities", "object[]", "仅 full 模式返回群体列表"),
            ("summary", "object", "群体数、成员数、核心节点数、桥接节点数"),
            ("warnings", "string[]", "主体解析或算法降级提示"),
        ],
        """{
  "subjectName": "徐工集团工程机械股份有限公司",
  "depth": 3,
  "responseMode": "summary"
}""",
        """{
  "success": true,
  "traceId": "trc_community_001",
  "data": {
    "subject": {"id": "4:...:1083761", "name": "徐工集团工程机械股份有限公司", "type": "COMPANY"},
    "targetCommunity": {"communityId": 2, "name": "徐工集团工程机械股份有限公司关联群体", "size": 88, "riskScore": 55.0, "riskLevel": "low"},
    "keyMembers": [{"id": "4:...:1083761", "name": "徐工集团工程机械股份有限公司", "type": "COMPANY", "role": "core"}]
  },
  "summary": {"communityCount": 7, "memberCount": 1000, "coreNodeCount": 6, "bridgeNodeCount": 0},
  "warnings": []
}""",
        req_note="简化字段 subjectName/subjectId 对应 public 路由；内部 /api/v1/governance/community-discovery 使用 seedNames/seedIds/maxHop，不应与本契约混用。")

    api_intro(doc, "7", "风险传导路径分析 API", "/api/v1/governance/risk-paths",
              "从一个或多个风险种子主体出发，抽取关联子图、识别群体并枚举风险传导路径，返回路径评分、群体级路径和前端视图模型。")
    api_fields_examples(doc,
        [
            ("seedNames", "string[]", "条件必填", "[]", "种子主体名称；与 seedIds 至少一项非空"),
            ("seedIds", "string[]", "条件必填", "[]", "种子节点 ID，优先于 seedNames"),
            ("maxHop", "integer", "否", "3", "子图扩展深度，1-5"),
            ("maxPathLength", "integer", "否", "4", "最大路径长度，2-8"),
            ("method", "string", "否", "auto", "群体发现方法"),
            ("communityMode", "string", "否", "expanded", "群体发现模式"),
            ("includeCommunityDiscovery", "boolean", "否", "true", "是否执行并返回群体摘要"),
            ("includeCommunityPath", "boolean", "否", "true", "是否返回群体级路径"),
            ("includeNodePath", "boolean", "否", "true", "是否返回节点级路径"),
            ("riskRelationWhitelist", "string[]", "否", "[]", "风险关系白名单"),
            ("subgraphPathLimit", "integer", "否", "5000", "子图阶段路径上限，50-10000"),
            ("riskPathLimit", "integer", "否", "20", "最终风险路径上限，1-100"),
            ("maxBranchPerNode", "integer", "否", "20", "每个节点最大分支，1-50"),
            ("minRiskScore", "integer", "否", "50", "最低风险分，0-100"),
            ("responseMode", "string", "否", "full", "full/summary"),
        ],
        [
            ("success", "boolean", "业务是否成功"),
            ("traceId", "string", "链路追踪 ID"),
            ("elapsedMs", "integer", "处理耗时"),
            ("summary", "object", "种子数、节点数、边数、候选路径数和各风险等级数量"),
            ("seedNodes", "Node[]", "解析后的种子节点"),
            ("communityDiscovery", "object", "群体发现摘要；可为 null"),
            ("riskPaths", "object[]", "节点级风险路径"),
            ("communityRiskPaths", "object[]", "群体级风险路径"),
            ("viewModel", "object", "前端高亮模型"),
            ("warnings", "string[]", "无路径、过滤或算法降级提示"),
            ("entityResolution", "object", "主体名称和节点 ID 解析过程"),
        ],
        """{
  "seedNames": ["徐工集团工程机械股份有限公司"],
  "seedIds": [],
  "maxHop": 3,
  "maxPathLength": 4,
  "method": "auto",
  "communityMode": "expanded",
  "includeCommunityDiscovery": true,
  "includeCommunityPath": true,
  "includeNodePath": true,
  "subgraphPathLimit": 5000,
  "riskPathLimit": 20,
  "maxBranchPerNode": 20,
  "minRiskScore": 50,
  "responseMode": "full"
}""",
        """{
  "success": true,
  "traceId": "trc_risk_001",
  "elapsedMs": 1380,
  "summary": {"seedNodeCount": 1, "nodeCount": 500, "edgeCount": 643, "communityCount": 26, "candidatePathCount": 100, "riskPathCount": 1, "highRiskCount": 1, "mediumRiskCount": 0, "lowRiskCount": 0},
  "seedNodes": [{"id": "4:...:1083761", "labels": ["COMPANY", "Subject"], "properties": {"name": "徐工集团工程机械股份有限公司"}}],
  "communityDiscovery": {"seedCommunityId": 1, "selectedMethod": "louvain_networkx", "communityCount": 26},
  "riskPaths": [{"pathId": "path-1", "riskLevel": "high", "score": 86, "nodeIds": ["4:...:1083761", "4:...:200"], "edgeIds": ["5:...:900"], "relations": ["GUARANTEE"], "pathDescription": "主体通过担保关系关联高风险企业。", "evidence": []}],
  "communityRiskPaths": [],
  "viewModel": {"highlightNodeIds": ["4:...:1083761", "4:...:200"], "highlightEdgeIds": ["5:...:900"], "defaultSelectedPathId": "path-1"},
  "warnings": [],
  "entityResolution": {"resolvedSeedNames": ["徐工集团工程机械股份有限公司"]}
}""",
        req_note="已按当前代码默认值统一：maxHop=3、riskPathLimit=20、maxBranchPerNode=20、minRiskScore=50。",
        resp_note="路径示例保持 nodeIds 数量 = edgeIds/relations 数量 + 1，避免原示例中的路径结构不一致。")

    api_intro(doc, "8", "协同治理合规报告 API", "/api/v1/governance/compliance-report",
              "自动编排群体发现、风险路径分析与合规报告生成。支持仅传主体的简化调用，也支持复用预计算的群体、子图或风险路径数据；摘要模式返回精简报告结构。")
    api_fields_examples(doc,
        [
            ("subjectName", "string", "条件必填", "-", "主体名称"),
            ("subjectId", "string", "条件必填", "-", "主体节点 ID，优先于名称"),
            ("query", "string", "否", "自动生成", "报告分析要求"),
            ("seedNames", "string[]", "否", "[]", "高级调用：种子主体名称"),
            ("seedIds", "string[]", "否", "[]", "高级调用：种子节点 ID"),
            ("focusEntities", "string[]", "否", "[]", "重点关注主体"),
            ("depth", "integer", "否", "null", "简化调用深度；未传时使用 maxHop"),
            ("maxHop", "integer", "否", "2", "内部分析深度，1-5"),
            ("maxPathLength", "integer", "否", "4", "最大路径长度，2-8"),
            ("method", "string", "否", "auto", "群体发现方法"),
            ("communityMode", "string", "否", "expanded", "群体发现模式"),
            ("minCommunitySize", "integer", "否", "2", "最小群体规模"),
            ("pathLimit", "integer", "否", "5000", "群体发现阶段路径上限"),
            ("maxNodes", "integer", "否", "1000", "最大节点数"),
            ("riskPathLimit", "integer", "否", "10", "报告使用的风险路径上限"),
            ("maxBranchPerNode", "integer", "否", "10", "每节点最大分支"),
            ("minRiskScore", "integer", "否", "0", "最低风险分"),
            ("includeRawSubgraph", "boolean", "否", "true", "是否保留原始子图"),
            ("includeCommunityGraph", "boolean", "否", "true", "是否包含群体图"),
            ("includeCommunityPath", "boolean", "否", "true", "是否包含群体路径"),
            ("includeNodePath", "boolean", "否", "true", "是否包含节点路径"),
            ("exportFormats", "string[]", "否", "[]", "导出格式，如 [\"docx\"]"),
            ("exportWord", "boolean|null", "否", "null", "兼容字段：是否导出 Word"),
            ("reportOptions", "object", "否", "{}", "报告交付、下载 URL、路径和 Base64 设置"),
            ("responseMode", "string", "否", "summary", "summary/full"),
            ("sessionId", "string", "否", "空", "会话 ID"),
            ("roundId", "integer", "否", "1", "轮次 ID"),
        ],
        [
            ("success", "boolean", "业务是否成功"),
            ("traceId", "string", "链路追踪 ID"),
            ("data.subject", "object", "摘要模式：主体信息"),
            ("data.riskAssessment", "object", "摘要模式：风险等级、总分和概述"),
            ("data.complianceAssessment", "object", "摘要模式：匹配规则数和违规数"),
            ("data.keyFindings", "string[]", "摘要模式：关键发现"),
            ("data.governanceActions", "object[]", "摘要模式：治理行动"),
            ("data.report", "object", "摘要模式：报告 ID、标题、生成时间和下载信息"),
            ("summary", "object", "摘要模式：风险、分数、路径数和导出状态"),
            ("report/exportFiles", "object", "完整模式：报告正文和导出文件元数据"),
            ("pipelineTrace", "object", "完整模式：内部编排链路摘要"),
            ("elapsedMs", "integer", "完整模式：处理耗时"),
            ("warnings", "string[]", "生成或导出提示"),
        ],
        """{
  "subjectName": "徐工集团工程机械股份有限公司",
  "depth": 3,
  "exportWord": true,
  "responseMode": "summary"
}""",
        """{
  "success": true,
  "traceId": "trc_report_001",
  "data": {
    "subject": {"id": "4:...:1083761", "name": "徐工集团工程机械股份有限公司", "type": "COMPANY"},
    "riskAssessment": {"riskLevel": "high", "totalScore": 82.6, "summary": "总体风险较高。"},
    "complianceAssessment": {"matchedRuleCount": 3, "violationCount": 2},
    "keyFindings": ["主体存在高风险跨群体传导链路"],
    "responsibleEntities": [],
    "governanceActions": [],
    "report": {"reportId": "WIND-COMP-001", "title": "徐工集团工程机械股份有限公司协同治理报告", "generatedAt": "2026-07-21 18:00:00", "download": {"fileName": "WIND-COMP-001.docx", "downloadUrl": "/api/v1/governance/compliance-report/files/WIND-COMP-001.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}}
  },
  "summary": {"riskLevel": "high", "totalScore": 82.6, "pathCount": 5, "exported": true},
  "warnings": []
}""",
        req_note="未传 depth 时，当前代码使用 maxHop，默认值为 2；只有显式传 depth=3 时才按 3 层分析。",
        resp_note="responseMode=summary 返回统一 data/summary 外壳；responseMode=full 还会返回完整报告、导出文件、pipelineTrace 和更多分析数据。")


def main():
    doc = Document(SOURCE)
    body = doc._element.body
    marker = None
    deleting = False
    for child in list(body):
        text = element_text(child)
        if not deleting and text.startswith("4."):
            deleting = True
        if deleting and text.startswith("9."):
            marker = child
            deleting = False
            break
        if deleting:
            body.remove(child)
    if marker is None:
        marker = body.sectPr

    before = list(body)
    add_new_sections(doc)
    after = list(body)
    appended = [el for el in after if el not in before and el is not body.sectPr]
    for el in appended:
        body.remove(el)
        marker.addprevious(el)

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    doc.save(TARGET)
    print(TARGET)


if __name__ == "__main__":
    main()
