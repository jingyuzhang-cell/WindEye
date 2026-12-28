from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "调用API" / "五个开放API接口开发方案.docx"

NAVY = "17365D"
BLUE = "2E74B5"
LIGHT_BLUE = "E8EEF5"
PALE_BLUE = "F3F7FB"
LIGHT_GRAY = "F2F4F7"
MID_GRAY = "667085"
GREEN = "137333"
AMBER = "8A6116"
RED = "9B1C1C"
WHITE = "FFFFFF"
BLACK = "1F2937"


def set_font(run, size=11, bold=False, color=BLACK, name="Calibri", italic=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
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
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def cell_margins(cell, top=80, start=120, bottom=80, end=120):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for tag, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{tag}"))
        if node is None:
            node = OxmlElement(f"w:{tag}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_table_geometry(table, widths):
    total = sum(widths)
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.first_child_found_in("w:tblW")
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(total))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_ind = tbl_pr.first_child_found_in("w:tblInd")
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_pr.append(tbl_ind)
    tbl_ind.set(qn("w:w"), "120")
    tbl_ind.set(qn("w:type"), "dxa")
    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)
    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            width = widths[min(idx, len(widths) - 1)]
            cell.width = Inches(width / 1440)
            tc_w = cell._tc.get_or_add_tcPr().first_child_found_in("w:tcW")
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                cell._tc.get_or_add_tcPr().append(tc_w)
            tc_w.set(qn("w:w"), str(width))
            tc_w.set(qn("w:type"), "dxa")
            cell_margins(cell)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def set_repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    flag = OxmlElement("w:tblHeader")
    flag.set(qn("w:val"), "true")
    tr_pr.append(flag)


def add_para(doc, text="", *, size=11, bold=False, color=BLACK, after=6, before=0,
             align=WD_ALIGN_PARAGRAPH.LEFT, italic=False, style=None, keep=False):
    p = doc.add_paragraph(style=style)
    p.alignment = align
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.25
    p.paragraph_format.keep_with_next = keep
    r = p.add_run(text)
    set_font(r, size=size, bold=bold, color=color, italic=italic)
    return p


def add_rich_para(doc, parts, *, after=6, before=0):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.25
    for text, opts in parts:
        r = p.add_run(text)
        set_font(r, **opts)
    return p


def add_heading(doc, text, level=1):
    p = doc.add_paragraph(style=f"Heading {level}")
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    return p


def add_bullet(doc, text, level=0):
    p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.25
    r = p.add_run(text)
    set_font(r, 10.5)
    return p


def add_number(doc, text):
    p = doc.add_paragraph(style="List Number")
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.25
    r = p.add_run(text)
    set_font(r, 10.5)
    return p


def add_table(doc, headers, rows, widths, *, header_fill=LIGHT_BLUE, font_size=9):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0]
    set_repeat_header(hdr)
    for idx, text in enumerate(headers):
        cell = hdr.cells[idx]
        shade(cell, header_fill)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(str(text))
        set_font(r, font_size, bold=True, color=NAVY)
    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            p = cells[idx].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(str(value))
            set_font(r, font_size, color=BLACK, name="Consolas" if "`" in str(value) else "Calibri")
    set_table_geometry(table, widths)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return table


def add_callout(doc, label, text, color=BLUE, fill=PALE_BLUE):
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    shade(cell, fill)
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.2
    r = p.add_run(f"{label}  ")
    set_font(r, 10.5, bold=True, color=color)
    r = p.add_run(text)
    set_font(r, 10.5, color=BLACK)
    set_table_geometry(table, [9360])
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_code(doc, text):
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    shade(cell, "F7F8FA")
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.05
    for idx, line in enumerate(text.strip().splitlines()):
        r = p.add_run(line)
        set_font(r, 8.5, color=BLACK, name="Consolas")
        if idx < len(text.strip().splitlines()) - 1:
            r.add_break()
    set_table_geometry(table, [9360])
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def page_break(doc):
    doc.add_page_break()


def configure_styles(doc):
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor.from_string(BLACK)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.25
    for name, size, color, before, after in (
        ("Heading 1", 16, BLUE, 18, 10),
        ("Heading 2", 13, BLUE, 14, 7),
        ("Heading 3", 12, NAVY, 10, 5),
    ):
        style = styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(color)
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True
    for name in ("List Bullet", "List Bullet 2", "List Number"):
        style = styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(10.5)
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.paragraph_format.space_after = Pt(4)
        style.paragraph_format.line_spacing = 1.25


def add_header_footer(section):
    hp = section.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    hp.paragraph_format.space_after = Pt(0)
    r = hp.add_run("WindEye 开放 API｜开发方案")
    set_font(r, 8.5, bold=True, color=MID_GRAY)
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = fp.add_run("外部集成版 v1.0｜2026-07-21")
    set_font(r, 8.5, color=MID_GRAY)


def add_api_section(doc, number, title, path, purpose, fields, mapping, request, response,
                    rules, acceptance):
    add_heading(doc, f"{number}. {title}", 1)
    add_table(doc, ["项目", "设计"], [
        ("开放路径", path),
        ("HTTP 方法", "POST"),
        ("业务目标", purpose),
        ("默认模式", "detailLevel=summary"),
    ], [2160, 7200], font_size=9.5)
    add_heading(doc, "请求字段", 2)
    add_table(doc, ["字段", "类型", "必填", "默认值", "说明"], fields,
              [1500, 1050, 900, 1350, 4560], font_size=8.5)
    add_heading(doc, "请求示例", 2)
    add_code(doc, request)
    add_heading(doc, "响应示例", 2)
    add_code(doc, response)
    add_heading(doc, "内部能力映射", 2)
    add_table(doc, ["开放层动作", "内部实现"], mapping, [3000, 6360], font_size=9)
    add_heading(doc, "业务规则", 2)
    for item in rules:
        add_bullet(doc, item)
    add_heading(doc, "验收要点", 2)
    for item in acceptance:
        add_bullet(doc, item)


def build():
    doc = Document()
    configure_styles(doc)
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Inches(0.35)
    section.footer_distance = Inches(0.35)
    add_header_footer(section)

    add_para(doc, "开放 API 开发方案", size=30, bold=True, color=NAVY, after=6, before=24)
    add_para(doc, "面向第三方的五个简化接口、适配层与交付标准", size=15, color=BLUE, after=18)
    add_table(doc, ["文档属性", "内容"], [
        ("版本", "v1.0"),
        ("发布日期", "2026-07-21"),
        ("适用范围", "/api/open/v1/*"),
        ("目标读者", "产品、后端、测试、运维、第三方集成团队"),
        ("兼容策略", "保留 /api/v1/*；新增开放适配层，不破坏现有前端"),
    ], [2100, 7260], font_size=9.5)
    add_callout(doc, "核心决策", "不直接把现有内部接口暴露给第三方。新增开放适配层，统一业务字段、响应外壳、鉴权、限流和错误码；算法选择、Neo4j 标识及前端可视化字段继续留在内部。")
    add_heading(doc, "预期效果", 1)
    for text in (
        "第三方只需掌握接口地址、API Key、少量业务字段和 data 中的结果。",
        "五个接口请求字段收敛到 entity/entityId/depth/limit/detailLevel 等统一命名。",
        "默认返回摘要，避免一次返回数千节点、重复图结构或前端专用模型。",
        "现有 /api/v1/* 保持不变，降低改造风险并支持渐进迁移。",
    ):
        add_bullet(doc, text)

    page_break(doc)
    add_heading(doc, "1. 总体架构与边界", 1)
    add_code(doc, """
第三方系统
  -> API 网关（TLS、X-API-Key、限流、审计）
  -> /api/open/v1/* 开放适配层
       - 请求校验与主体解析
       - 默认策略与内部参数映射
       - 外部稳定 ID 映射
       - 结果裁剪、脱敏与统一错误处理
  -> /api/v1/* 现有内部接口/服务函数
  -> Neo4j、图算法服务、报告服务
""")
    add_heading(doc, "1.1 开放层职责", 2)
    for text in (
        "把 entity 或 entityId 解析为内部 seedIds/node_id，调用方无需理解 Neo4j elementId。",
        "集中管理算法策略；不开放 method、communityMode、maxBranchPerNode、subgraphPathLimit 等工程参数。",
        "把 labels、properties、COMPANY_NM、viewModel、communityGraph 等内部结构转换为稳定业务对象。",
        "对数组做默认截断，对 full 模式设置硬上限，并返回 truncated/nextCursor 等可解释信息。",
        "开放路由直接调用共享服务层，不通过本机 HTTP 回调内部路由。",
    ):
        add_bullet(doc, text)
    add_heading(doc, "1.2 本期不做", 2)
    for text in (
        "不删除、不重命名现有 /api/v1/* 路由。",
        "不向第三方开放任意 Cypher、任意关系白名单或算法插件选择。",
        "不承诺 Neo4j elementId、原始标签及数据库属性名的长期稳定性。",
        "不在同步接口中无上限返回完整图谱。超大结果后续通过异步任务或分页导出实现。",
    ):
        add_bullet(doc, text)

    add_heading(doc, "2. 统一开放契约", 1)
    add_heading(doc, "2.1 基础地址与请求头", 2)
    add_table(doc, ["项目", "约定"], [
        ("Base URL", "https://{host}/api/open/v1"),
        ("认证", "X-API-Key: partner_xxxxx"),
        ("内容类型", "application/json; charset=utf-8"),
        ("幂等键", "报告生成建议传 Idempotency-Key"),
        ("链路追踪", "客户端可传 X-Request-Id；服务端始终返回 traceId"),
        ("版本", "URL 主版本 v1；兼容新增字段不升主版本，破坏性变更升 v2"),
    ], [2100, 7260], font_size=9.5)
    add_heading(doc, "2.2 统一成功响应", 2)
    add_code(doc, """
{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc_01J...",
  "data": {},
  "meta": {"apiVersion": "v1", "elapsedMs": 128}
}
""")
    add_heading(doc, "2.3 统一失败响应", 2)
    add_code(doc, """
{
  "success": false,
  "code": "ENTITY_NOT_FOUND",
  "message": "未找到指定主体",
  "traceId": "trc_01J...",
  "data": null,
  "details": [{"field": "entity", "reason": "no_match"}]
}
""")
    add_table(doc, ["HTTP", "错误码", "适用场景"], [
        ("400", "INVALID_REQUEST", "字段缺失、类型错误、枚举值非法"),
        ("401", "INVALID_API_KEY", "API Key 缺失、无效或已停用"),
        ("403", "ACCESS_DENIED", "调用方无接口或数据范围权限"),
        ("404", "ENTITY_NOT_FOUND", "主体名称/ID 无匹配结果"),
        ("409", "ENTITY_AMBIGUOUS", "名称命中多个主体，需要 entityId"),
        ("422", "ANALYSIS_NOT_AVAILABLE", "主体存在但缺少可分析数据"),
        ("429", "RATE_LIMITED", "超过租户或接口频率限制"),
        ("500", "INTERNAL_ERROR", "未分类的服务端错误"),
        ("503", "DEPENDENCY_UNAVAILABLE", "图数据库、算法或报告服务不可用"),
    ], [900, 2700, 5760], font_size=8.5)

    page_break(doc)
    add_heading(doc, "3. 统一业务模型", 1)
    add_table(doc, ["对象", "标准字段", "说明"], [
        ("Entity", "id, name, type, riskLevel?", "id 为开放层稳定 ID；不返回 elementId 和原始 labels"),
        ("Relation", "source, type, target, description?", "关系类型输出稳定代码，可附中文名称"),
        ("Community", "id, name, size, riskLevel, keyMembers", "不默认返回 communityGraph/entityCommunityMap"),
        ("RiskPath", "id, riskLevel, score, description, steps, evidence", "steps 数量应等于节点数减一"),
        ("Report", "reportId, subject, riskLevel, summary, recommendations, download", "下载地址使用短期签名 URL"),
    ], [1500, 3100, 4760], font_size=8.5)
    add_heading(doc, "3.1 通用请求字段", 2)
    add_table(doc, ["字段", "类型", "规则"], [
        ("entity", "string", "主体名称；与 entityId 至少传一个"),
        ("entityId", "string", "开放层稳定主体 ID；优先级高于 entity"),
        ("depth", "integer", "默认 2；开放范围 1-3，服务端硬上限 3"),
        ("limit", "integer", "列表默认 10；最大 100，具体接口可收紧"),
        ("detailLevel", "string", "summary/full；默认 summary"),
        ("cursor", "string", "列表翻页游标；禁止用数据库内部游标"),
    ], [1600, 1400, 6360], font_size=9)
    add_heading(doc, "3.2 稳定 ID 策略", 2)
    for text in (
        "新增 external_entity_map：external_id、internal_element_id、entity_type、source、created_at、updated_at。",
        "external_id 使用不可推断的 ent_{ULID} 或 UUID；不得把 Neo4j elementId 直接作为外部 ID。",
        "内部节点合并或迁移时更新映射，不改变已发布 external_id。",
        "响应中如需调试内部 ID，只允许在受控运维日志中记录，不返回给第三方。",
    ):
        add_bullet(doc, text)

    page_break(doc)
    add_api_section(doc, "4", "主体搜索", "/api/open/v1/search",
        "根据关键词查找可用于后续分析的主体，返回稳定业务 ID。",
        [
            ("keyword", "string", "是", "-", "2-100 字符"),
            ("type", "string", "否", "all", "all/company/person/fund/security"),
            ("limit", "integer", "否", "10", "1-50"),
            ("cursor", "string", "否", "-", "下一页游标"),
        ],
        [
            ("keyword -> query", "调用 graph search-all 的中心节点检索能力"),
            ("type -> type", "内部类型映射；开放枚举转换为内部标签"),
            ("limit", "内部 nodeLimit，开放层只保留 matchedNodes"),
            ("结果转换", "生成/查询 external_id，丢弃 labels/properties/edges/triples"),
        ],
        """{
  "keyword": "徐工集团",
  "type": "company",
  "limit": 10
}""",
        """{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc_001",
  "data": {
    "items": [{
      "id": "ent_01JXG...",
      "name": "徐工集团工程机械股份有限公司",
      "type": "company"
    }],
    "total": 1,
    "nextCursor": null
  }
}""",
        [
            "keyword 必须去除首尾空格；禁止空字符串和仅通配符输入。",
            "同名多主体全部返回，由调用方用 id 选定；后续分析不做静默猜测。",
            "默认不展开关系，不返回图谱节点和边。",
        ],
        [
            "搜索结果不包含 Neo4j labels、properties、elementId。",
            "limit=51 返回 400；非法 type 返回 INVALID_REQUEST。",
            "同一内部实体跨多次调用返回相同开放 ID。",
        ])

    page_break(doc)
    add_api_section(doc, "5", "关联关系查询", "/api/open/v1/relations",
        "以确定主体为中心查询有限深度的业务关系，替代直接暴露 N 跳子图。",
        [
            ("entity", "string", "条件必填", "-", "主体名称"),
            ("entityId", "string", "条件必填", "-", "优先于 entity"),
            ("depth", "integer", "否", "2", "1-3"),
            ("limit", "integer", "否", "20", "1-100"),
            ("detailLevel", "string", "否", "summary", "summary/full"),
        ],
        [
            ("主体解析", "entityId 直连映射；entity 先执行精确/模糊解析"),
            ("depth -> depth", "调用 graph expand/{node_id}"),
            ("limit", "同时约束 nodeLimit 和开放结果条数"),
            ("结果转换", "nodes/edges -> center/relations/relatedEntities"),
        ],
        """{
  "entityId": "ent_01JXG...",
  "depth": 2,
  "limit": 20
}""",
        """{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc_002",
  "data": {
    "center": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司", "type": "company"},
    "relations": [{
      "source": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司"},
      "type": "INVEST",
      "typeName": "投资",
      "target": {"id": "ent_01JY0...", "name": "某关联企业", "type": "company"}
    }],
    "total": 1,
    "truncated": false
  }
}""",
        [
            "summary 只返回关系和精简主体；full 可附 evidence，但仍不返回原始 properties。",
            "关系方向必须稳定；source/target 不随 Neo4j 查询方向随机变化。",
            "超出上限时设置 truncated=true，不静默伪装为完整结果。",
        ],
        [
            "同一边不在 relations 中重复出现。",
            "depth 默认 2，最大 3；超过上限返回 400。",
            "每个 source/target 都使用开放层稳定 ID。",
        ])

    page_break(doc)
    add_api_section(doc, "6", "风险主体群体发现", "/api/open/v1/community",
        "识别主体所属风险群体及关键成员，隐藏社区算法和子图构建参数。",
        [
            ("entity", "string", "条件必填", "-", "主体名称"),
            ("entityId", "string", "条件必填", "-", "优先于 entity"),
            ("limit", "integer", "否", "10", "关键成员数量，1-50"),
            ("detailLevel", "string", "否", "summary", "summary/full"),
        ],
        [
            ("entity/entityId", "映射为 public governance community-discovery 的 subjectName/subjectId"),
            ("内部策略", "depth=3、method=auto、communityMode=expanded，由配置中心维护"),
            ("结果转换", "targetCommunity/keyMembers -> community/keyMembers"),
            ("full 模式", "visualization 可选返回，但与业务字段隔离"),
        ],
        """{
  "entity": "徐工集团工程机械股份有限公司"
}""",
        """{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc_003",
  "data": {
    "subject": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司", "type": "company"},
    "community": {"id": "com_02", "name": "徐工集团关联群体", "size": 88, "riskLevel": "medium", "riskScore": 55},
    "keyMembers": [
      {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司", "type": "company", "role": "core"}
    ]
  }
}""",
        [
            "第三方不能传 method、communityMode、maxHop、pathLimit 或 relationWhitelist。",
            "关键成员默认 10 个，按 core、bridge、member 和稳定排序规则输出。",
            "群体 ID 为开放层生成的稳定 ID，不直接承诺内部 communityId 永久不变。",
        ],
        [
            "只传 entity 即可成功调用；类型固定为 string。",
            "summary 不出现 communityGraph、entityCommunityMap、labelDistribution。",
            "无群体结果时返回成功空结果或 ANALYSIS_NOT_AVAILABLE，规则必须唯一且文档化。",
        ])

    page_break(doc)
    add_api_section(doc, "7", "风险路径分析", "/api/open/v1/risk-paths",
        "返回可解释的高价值风险传导路径，隐藏社区、子图、分支和枚举算法参数。",
        [
            ("entity", "string", "条件必填", "-", "主体名称"),
            ("entityId", "string", "条件必填", "-", "优先于 entity"),
            ("topK", "integer", "否", "5", "1-20"),
            ("minRiskLevel", "string", "否", "medium", "low/medium/high"),
            ("detailLevel", "string", "否", "summary", "summary/full"),
        ],
        [
            ("entity/entityId", "映射为 public governance risk-paths 的 subjectName/subjectId"),
            ("topK -> maxPaths", "内部 riskPathLimit 由适配层约束"),
            ("minRiskLevel", "适配层转换为分数阈值或结果后过滤"),
            ("结果转换", "riskPaths -> paths；nodeIds/relations -> 有序 steps"),
        ],
        """{
  "entityId": "ent_01JXG...",
  "topK": 5,
  "minRiskLevel": "medium"
}""",
        """{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc_004",
  "data": {
    "subject": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司"},
    "pathCount": 1,
    "paths": [{
      "id": "path_01",
      "riskLevel": "high",
      "score": 86,
      "description": "主体通过担保关系关联某企业，该企业发生债务违约事件。",
      "steps": [
        {"from": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司"}, "relation": "GUARANTEE", "relationName": "担保", "to": {"id": "ent_01JY0...", "name": "某关联企业"}},
        {"from": {"id": "ent_01JY0...", "name": "某关联企业"}, "relation": "TRIGGERS", "relationName": "触发", "to": {"id": "evt_01...", "name": "债务违约事件"}}
      ],
      "evidenceCount": 3
    }]
  }
}""",
        [
            "steps 必须有序且连续：steps[i].to.id = steps[i+1].from.id。",
            "不对外返回 communityDiscovery、communityRiskPaths、viewModel、highlight*。",
            "full 模式可返回 evidence[]，每条证据包含来源、摘要、发生时间和可信度。",
            "风险分数算法可升级，但同一主版本内 riskLevel 枚举和字段语义保持稳定。",
        ],
        [
            "topK 默认 5，最大 20；返回路径数不得超过 topK。",
            "每条路径关系数等于节点数减一，不允许示例中的断裂路径。",
            "minRiskLevel 过滤结果准确；无路径时 paths=[]、pathCount=0。",
        ])

    page_break(doc)
    add_api_section(doc, "8", "治理报告生成", "/api/open/v1/governance-report",
        "编排群体发现、风险路径和治理建议，生成可下载的治理报告。",
        [
            ("entity", "string", "条件必填", "-", "主体名称"),
            ("entityId", "string", "条件必填", "-", "优先于 entity"),
            ("format", "string", "否", "docx", "docx/json"),
            ("detailLevel", "string", "否", "summary", "summary/full"),
        ],
        [
            ("entity/entityId", "映射为 public governance compliance-report 的 subjectName/subjectId"),
            ("format=docx", "includeDocx=true；服务端生成报告文件"),
            ("内部链路", "community-discovery -> risk-paths -> compliance report"),
            ("结果转换", "风险评估、关键发现、治理行动和下载元数据统一映射"),
        ],
        """{
  "entityId": "ent_01JXG...",
  "format": "docx"
}""",
        """{
  "success": true,
  "code": "OK",
  "message": "报告生成成功",
  "traceId": "trc_005",
  "data": {
    "reportId": "WIND-GOV-001",
    "subject": {"id": "ent_01JXG...", "name": "徐工集团工程机械股份有限公司"},
    "riskLevel": "high",
    "summary": "共识别 5 条主要风险路径，涉及 3 个关键主体。",
    "recommendations": ["优先复核高风险担保关系", "核验相关事件和法规依据"],
    "download": {
      "fileName": "WIND-GOV-001.docx",
      "url": "https://api.example.com/files/signed/...",
      "expiresAt": "2026-07-21T18:00:00+08:00"
    }
  }
}""",
        [
            "建议实现 Idempotency-Key：相同调用方、主体和请求在有效期内返回同一 reportId。",
            "下载 URL 必须为短期签名地址，不返回服务器文件路径。",
            "同步生成超过 30 秒时应升级为异步任务：202 + taskId，并提供任务查询接口。",
            "名称使用 governance-report，旧 compliance-report 保留为内部兼容路径。",
        ],
        [
            "默认生成 DOCX；文件可下载、MIME 类型正确且过期后不可访问。",
            "相同幂等键重复请求不重复生成文件。",
            "报告生成失败不返回伪成功，使用 REPORT_GENERATION_FAILED 或 DEPENDENCY_UNAVAILABLE。",
        ])

    page_break(doc)
    add_heading(doc, "9. 安全、限流与审计", 1)
    add_table(doc, ["控制项", "开发要求", "建议默认值"], [
        ("API Key", "哈希存储；支持租户、状态、接口权限和轮换时间", "每个合作方独立 Key"),
        ("传输安全", "仅 HTTPS；拒绝明文生产流量", "TLS 1.2+"),
        ("限流", "按 tenant + endpoint 计数，返回 Retry-After", "搜索 120/min；分析 30/min；报告 5/min"),
        ("并发", "限制长任务并发，防止图查询拖垮服务", "分析 5；报告 2/租户"),
        ("超时", "开放层设置总超时并向下传递 deadline", "搜索 10s；关系 20s；分析 60s；报告 120s"),
        ("审计", "记录 tenant、endpoint、traceId、状态、耗时、结果数量", "不记录完整敏感响应"),
        ("数据范围", "API Key 绑定可见数据源、主体类型或区域", "默认最小权限"),
        ("下载", "签名 URL、有效期、访问审计、防路径穿越", "15 分钟有效"),
    ], [1450, 5270, 2640], font_size=8.3)
    add_heading(doc, "10. 代码结构建议", 1)
    add_code(doc, """
backend/api/open_routes.py             # /api/open/v1/* 路由
backend/api/open_models.py             # 请求/响应 Pydantic 模型
backend/services/open_api/
  entity_resolver.py                   # entity/entityId 解析
  external_id_service.py               # 稳定 ID 映射
  request_mapper.py                    # 开放参数 -> 内部参数
  response_mapper.py                   # 内部结果 -> 业务对象
  policy_service.py                    # 算法默认策略和结果上限
  api_key_service.py                   # Key 鉴权与租户权限
  audit_service.py                     # 调用审计
backend/tests/open_api/                 # 契约、权限、限流、回归测试
""")
    add_callout(doc, "实现注意", "开放路由应复用抽取后的 service 层函数，避免在同一进程内通过 HTTP 调用 /api/v1/*。第一阶段可调用现有 handler 逻辑，但应尽快把数据库与算法编排下沉到服务层。", color=AMBER, fill="FFF8E8")

    page_break(doc)
    add_heading(doc, "11. 分阶段实施计划", 1)
    add_table(doc, ["阶段", "工作内容", "交付物", "完成标准"], [
        ("P0 契约冻结", "确认路径、字段、枚举、错误码、上限和兼容策略", "OpenAPI 3.1 文件、示例 JSON、评审记录", "产品/后端/测试/安全共同签字"),
        ("P1 基础设施", "API Key、中间件、统一响应、traceId、审计、限流", "鉴权与网关能力", "未授权/超限/异常场景全部可测"),
        ("P2 搜索与关系", "实现 search、relations、稳定 ID 映射", "2 个开放接口", "契约测试与内部结果对账通过"),
        ("P3 分析接口", "实现 community、risk-paths 及裁剪规则", "2 个分析接口", "不暴露内部算法和图数据库字段"),
        ("P4 报告接口", "实现报告、签名下载、幂等和异步预案", "governance-report", "下载、安全与重复调用测试通过"),
        ("P5 试点发布", "沙箱、调用示例、SDK/脚本、监控和告警", "第三方接入包", "至少 1 家合作方完成端到端联调"),
    ], [1250, 3500, 2300, 2310], font_size=8.2)
    add_heading(doc, "12. 测试与验收清单", 1)
    for text in (
        "契约测试：五个接口的请求/响应均由 OpenAPI Schema 校验；示例 JSON 可直接执行。",
        "兼容测试：新增开放层后，现有前端调用和 /api/v1/* 回归测试无变化。",
        "字段泄漏测试：响应不得出现 elementId、labels、properties、COMPANY_NM、viewModel、highlight*。",
        "边界测试：空值、超长名称、非法枚举、超上限 depth/limit/topK、重复请求均有确定结果。",
        "数据一致性：关系不重复；风险路径 steps 连续；数量字段与数组长度一致。",
        "安全测试：Key 失效/越权/轮换、限流、下载路径穿越、签名过期和敏感日志检查通过。",
        "性能测试：按接口目标 P95 和并发上限压测，依赖异常时快速失败并保留 traceId。",
        "第三方可用性：只阅读开放文档的开发人员可在 30 分钟内完成搜索和风险路径调用。",
    ):
        add_bullet(doc, text)

    add_heading(doc, "13. 发布与兼容策略", 1)
    for text in (
        "开放接口首发为 /api/open/v1/*；现有 /api/v1/* 标记 internal，不出现在第三方门户。",
        "v1 允许新增可选字段，但不得删除字段、改变类型、改变默认语义或收紧已公布枚举。",
        "破坏性变更发布 /api/open/v2/*，v1 至少保留约定的迁移周期。",
        "响应新增字段要求客户端忽略未知字段；服务端不得依赖客户端回传未知字段。",
        "每次发布生成变更日志、契约差异和可回滚版本，并以合作方为单位灰度。",
    ):
        add_bullet(doc, text)

    add_heading(doc, "14. 开发完成定义（Definition of Done）", 1)
    add_table(doc, ["类别", "必须满足"], [
        ("契约", "OpenAPI 文件、字段说明、错误码、可执行示例与实际实现一致"),
        ("实现", "五个开放路由、适配服务、稳定 ID、统一响应和异常处理完成"),
        ("安全", "API Key、权限、限流、TLS、审计和签名下载通过安全评审"),
        ("质量", "单元、契约、集成、性能、安全及 /api/v1 回归测试通过"),
        ("运维", "仪表盘覆盖请求量、成功率、P95、429、5xx、依赖错误和报告队列"),
        ("交付", "第三方指南、Postman/脚本、沙箱 Key、变更日志和支持联系人齐备"),
    ], [1700, 7660], font_size=9)
    add_callout(doc, "最终目标", "第三方通常只需提交 keyword 或 entity/entityId，即可获得稳定、精简、可解释的业务结果；WindEye 内部仍可使用原接口进行算法调试和精细控制。", color=GREEN, fill="EEF7F0")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    build()
