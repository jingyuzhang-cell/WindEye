from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import shutil

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "调用API" / "开放API.docx"
BACKUP = ROOT / "docs" / "调用API" / "开放API_修改前备份.docx"


def clear_runs(paragraph):
    for run in list(paragraph.runs):
        paragraph._p.remove(run._r)


def replace_paragraph_text(paragraph, text: str):
    template_rpr = None
    if paragraph.runs and paragraph.runs[0]._r.rPr is not None:
        template_rpr = deepcopy(paragraph.runs[0]._r.rPr)
    clear_runs(paragraph)
    run = paragraph.add_run(text)
    if template_rpr is not None:
        if run._r.rPr is not None:
            run._r.remove(run._r.rPr)
        run._r.insert(0, template_rpr)
    return paragraph


def remove_paragraph(paragraph):
    parent = paragraph._p.getparent()
    if parent is not None:
        parent.remove(paragraph._p)


def remove_table(table):
    parent = table._tbl.getparent()
    if parent is not None:
        parent.remove(table._tbl)


def clone_run_format(source_run, target_run):
    if source_run is not None and source_run._r.rPr is not None:
        if target_run._r.rPr is not None:
            target_run._r.remove(target_run._r.rPr)
        target_run._r.insert(0, deepcopy(source_run._r.rPr))


def set_cell_text(cell, text: str, template_cell=None):
    paragraph = cell.paragraphs[0]
    template_paragraph = template_cell.paragraphs[0] if template_cell is not None else paragraph
    template_run = template_paragraph.runs[0] if template_paragraph.runs else None
    template_ppr = deepcopy(template_paragraph._p.pPr) if template_paragraph._p.pPr is not None else None
    if template_ppr is not None:
        if paragraph._p.pPr is not None:
            paragraph._p.remove(paragraph._p.pPr)
        paragraph._p.insert(0, template_ppr)
    clear_runs(paragraph)
    run = paragraph.add_run(str(text))
    clone_run_format(template_run, run)


def set_table_rows(table, rows: list[list[str]]):
    header_template = deepcopy(table.rows[0]._tr)
    data_template = deepcopy(table.rows[1]._tr if len(table.rows) > 1 else table.rows[0]._tr)
    while len(table.rows) < len(rows):
        table._tbl.append(deepcopy(data_template))
    while len(table.rows) > len(rows):
        table._tbl.remove(table.rows[-1]._tr)
    for row_index, values in enumerate(rows):
        row = table.rows[row_index]
        template_row = header_template if row_index == 0 else data_template
        template_cells = template_row.tc_lst
        for cell_index, value in enumerate(values):
            template_cell = None
            if cell_index < len(template_cells):
                # Wrap the XML cell temporarily through the corresponding live
                # cell format by using the closest existing column template.
                template_cell = table.rows[0 if row_index == 0 else min(1, len(table.rows) - 1)].cells[
                    min(cell_index, len(row.cells) - 1)
                ]
            set_cell_text(row.cells[cell_index], value, template_cell=template_cell)


def main():
    if not BACKUP.exists():
        shutil.copy2(SOURCE, BACKUP)

    doc = Document(SOURCE)
    paragraphs = list(doc.paragraphs)
    tables = list(doc.tables)

    # 1. 接口总览
    set_table_rows(tables[1], [
        ["序号", "接口名称", "方法与路径", "输入", "输出", "用途"],
        ["1", "跨层关键词搜索", "POST /api/open/v1/graph/search-all", "query、depth、limit", "matchedNodes、nodes、relations、summary", "跨层搜索关键词并返回简化局部关系网络。"],
        ["2", "N跳关联展开", "POST /api/open/v1/graph/expand/{nodeId}", "nodeId、depth、limit", "centerNode、nodes、relations、summary", "使用搜索返回的稳定外部节点ID展开N跳关系。"],
        ["3", "风险群体发现", "POST /api/open/v1/community", "entity、topK", "subject、community、communities、keyMembers、summary", "识别主体所在风险群体、全部社区摘要及关键成员。"],
        ["4", "风险路径分析", "POST /api/open/v1/risk-paths", "entity、topK", "subject、pathCount、paths", "返回主要风险传导路径、等级和解释。"],
        ["5", "治理报告生成", "POST /api/open/v1/governance-report", "entity、format", "summary、recommendations、downloadUrl", "生成治理报告摘要和Word下载地址。"],
    ])

    # 2. 通用约定：明确匿名开放，不设置密钥。
    set_table_rows(tables[2], [
        ["项目", "约定"],
        ["Base URL", "http://10.0.226.101:8001"],
        ["调用方式", "匿名开放调用；无需登录、API Key、Authorization或Cookie，直接按接口路径提交JSON。"],
        ["命名规范", "HTTP路径使用kebab-case；JSON字段使用camelCase。"],
        ["字符编码", "UTF-8，支持中文企业名称、人员名称、事件和法规内容。"],
        ["主体参数", "entity可填写主体全称、常用名称或搜索接口返回的稳定外部节点ID。"],
        ["默认返回", "默认返回业务摘要，不对外返回Neo4j属性、算法参数和前端渲染模型。"],
    ])

    # 4. 跨层关键词搜索
    set_table_rows(tables[8], [
        ["项目", "内容"],
        ["接口名称", "跨层关键词搜索API"],
        ["HTTP方法", "POST"],
        ["路径", "/api/open/v1/graph/search-all"],
        ["核心作用", "仅输入关键词即可跨层搜索主体、事件、特征和法规；服务端统一控制图层、节点上限、关系上限、遍历与剪枝策略，并返回可直接用于N跳展开的稳定外部节点ID。"],
    ])
    set_table_rows(tables[9], [
        ["字段", "类型", "必填", "默认值", "范围及说明"],
        ["query", "string", "是", "—", "1～100字符；企业、人名、事件、风险或法规关键词。"],
        ["depth", "integer", "否", "1", "0～3；命中节点周边展开深度，0表示只搜索不展开。"],
        ["limit", "integer", "否", "500", "500～5000；直接命中及局部图节点数量上限。"],
    ])
    replace_paragraph_text(paragraphs[19], "4.3 Request 示例（最简/可选）")
    replace_paragraph_text(paragraphs[20], '''最简请求：
{
  "query": "徐工集团"
}

可选请求：
{
  "query": "徐工集团",
  "depth": 1,
  "limit": 500
}''')
    set_table_rows(tables[10], [
        ["字段", "类型", "说明"],
        ["success", "boolean", "请求是否成功。"],
        ["code", "string", "业务状态码，成功时为OK。"],
        ["message", "string", "处理结果说明。"],
        ["traceId", "string", "链路追踪ID。"],
        ["data.matchedNodes", "Entity[]", "直接命中的主体列表。"],
        ["data.nodes", "Entity[]", "命中及展开得到的简化节点列表。"],
        ["data.relations", "Relation[]", "简化关系，包含sourceId、source、relation、targetId、target。"],
        ["data.summary", "object", "matchedCount、nodeCount、relationCount。"],
    ])
    remove_paragraph(paragraphs[22])
    remove_table(tables[11])
    replace_paragraph_text(paragraphs[25], '''{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc-search-001",
  "data": {
    "matchedNodes": [
      {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company"}
    ],
    "nodes": [
      {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company"},
      {"id": "ent-000002", "name": "某关联企业", "type": "company"}
    ],
    "relations": [
      {
        "sourceId": "ent-000001",
        "source": "徐工集团工程机械股份有限公司",
        "relation": "投资",
        "targetId": "ent-000002",
        "target": "某关联企业"
      }
    ],
    "summary": {"matchedCount": 1, "nodeCount": 2, "relationCount": 1}
  }
}''')
    for paragraph in paragraphs[26:86]:
        remove_paragraph(paragraph)

    # 5. N跳关联展开
    set_table_rows(tables[12], [
        ["项目", "内容"],
        ["接口名称", "N跳关联展开API"],
        ["HTTP方法", "POST"],
        ["路径", "/api/open/v1/graph/expand/{nodeId}"],
        ["核心作用", "使用搜索接口返回的稳定外部节点ID展开N跳关系；请求体可为空，服务端固定关系范围、跨层策略、属性过滤、遍历与剪枝参数。"],
    ])
    set_table_rows(tables[13], [
        ["路径参数", "类型", "必填", "说明"],
        ["nodeId", "string", "是", "搜索接口返回的稳定外部节点ID，不接受Neo4j elementId。"],
    ])
    set_table_rows(tables[14], [
        ["Body字段", "类型", "必填", "默认值", "范围及说明"],
        ["depth", "integer", "否", "2", "1～3；N跳展开深度。"],
        ["limit", "integer", "否", "500", "500～5000；最大节点数量。"],
    ])
    replace_paragraph_text(paragraphs[91], "5.2 Request 示例（最简/可选）")
    replace_paragraph_text(paragraphs[92], '''最简请求：
POST /api/open/v1/graph/expand/ent-000001
{}

可选请求：
{
  "depth": 2,
  "limit": 500
}''')
    set_table_rows(tables[15], [
        ["字段", "类型", "说明"],
        ["success", "boolean", "请求是否成功。"],
        ["code", "string", "业务状态码，成功时为OK。"],
        ["message", "string", "处理结果说明。"],
        ["traceId", "string", "链路追踪ID。"],
        ["data.centerNode", "Entity", "中心节点对象。"],
        ["data.nodes", "Entity[]", "N跳范围内的关联节点。"],
        ["data.relations", "Relation[]", "简化后的业务关系。"],
        ["data.summary", "object", "depth、nodeCount、relationCount、truncated。"],
    ])
    replace_paragraph_text(paragraphs[96], '''{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc-expand-001",
  "data": {
    "centerNode": {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company"},
    "nodes": [
      {"id": "ent-000002", "name": "某关联企业", "type": "company"}
    ],
    "relations": [
      {
        "sourceId": "ent-000001",
        "source": "徐工集团工程机械股份有限公司",
        "relation": "投资",
        "targetId": "ent-000002",
        "target": "某关联企业"
      }
    ],
    "summary": {"depth": 2, "nodeCount": 2, "relationCount": 1, "truncated": false}
  }
}''')

    # 6. 风险群体发现
    set_table_rows(tables[17], [
        ["字段", "类型", "必填", "默认值", "说明"],
        ["entity", "string", "是", "—", "主体名称或搜索接口返回的稳定外部节点ID。"],
        ["topK", "integer", "否", "50", "关键成员数量，范围50～500。"],
    ])
    set_table_rows(tables[18], [
        ["字段", "类型", "说明"],
        ["subject", "Entity", "解析后的主体信息。"],
        ["community", "Community", "主体所在目标风险群体。"],
        ["communityCount", "integer", "本次发现的社区总数。"],
        ["communities", "Community[]", "全部社区摘要。"],
        ["keyMembers", "object[]", "关键成员，包含id、name、type、role。"],
        ["summary", "object", "communityCount、memberCount、targetCommunitySize。"],
    ])
    replace_paragraph_text(paragraphs[106], '''{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc-community-001",
  "data": {
    "subject": {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company"},
    "community": {"id": "community-02", "name": "徐工集团关联群体", "size": 88, "riskLevel": "medium"},
    "communityCount": 7,
    "communities": [
      {"id": "community-02", "name": "徐工集团关联群体", "size": 88, "riskLevel": "medium"}
    ],
    "keyMembers": [
      {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company", "role": "core"}
    ],
    "summary": {"communityCount": 7, "memberCount": 500, "targetCommunitySize": 88}
  }
}''')

    # 7. 风险路径
    set_table_rows(tables[21], [
        ["字段", "类型", "必填", "默认值", "说明"],
        ["entity", "string", "是", "—", "主体名称或搜索接口返回的稳定外部节点ID。"],
        ["topK", "integer", "否", "5", "路径数量，范围1～20。"],
    ])
    replace_paragraph_text(paragraphs[114], '''{
  "success": true,
  "code": "OK",
  "message": "success",
  "traceId": "trc-risk-paths-001",
  "data": {
    "subject": {"id": "ent-000001", "name": "徐工集团工程机械股份有限公司", "type": "company"},
    "pathCount": 1,
    "paths": [
      {
        "id": "path-001",
        "riskLevel": "high",
        "score": 86,
        "description": "该主体通过担保关系关联某企业，该企业发生债务违约事件。",
        "steps": [
          {"from": "徐工集团工程机械股份有限公司", "relation": "担保", "to": "某关联企业"}
        ],
        "evidenceCount": 3
      }
    ]
  }
}''')

    # 8. 治理报告
    set_table_rows(tables[24], [
        ["字段", "类型", "必填", "默认值", "说明"],
        ["entity", "string", "是", "—", "主体名称或搜索接口返回的稳定外部节点ID。"],
        ["format", "string", "否", "docx", "当前仅支持docx。"],
    ])
    replace_paragraph_text(paragraphs[122], '''成功响应：
{
  "success": true,
  "code": "OK",
  "message": "报告生成成功",
  "traceId": "trc-report-001",
  "data": {
    "reportId": "WIND-GOV-20260721-001",
    "subject": "徐工集团工程机械股份有限公司",
    "riskLevel": "high",
    "summary": "共识别2条主要高风险路径，涉及3个关键关联主体。",
    "recommendations": ["优先复核高风险担保关系", "核验相关事件和法规依据"],
    "downloadUrl": "http://10.0.226.101:8001/files/WIND-GOV-20260721-001.docx"
  }
}

报告生成失败时：
{
  "success": false,
  "code": "REPORT_EXPORT_FAILED",
  "message": "报告文件生成失败",
  "traceId": "trc-report-002",
  "data": null
}

format=docx时不得返回success=true且downloadUrl=null。''')

    doc.save(SOURCE)
    print(SOURCE)


if __name__ == "__main__":
    main()
