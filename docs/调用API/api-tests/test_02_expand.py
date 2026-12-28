"""N 度扩展子图 API 测试 — POST /api/v1/graph/expand/{node_id}（doc §4.6）"""

from __future__ import annotations

import urllib.parse

from api_test_common import (
    call_json,
    merge_request_body,
    parse_args,
    print_row,
    resolve_company_node,
    save_result,
)

# ---------------------------------------------------------------------------
# 默认连接与查询配置（可直接在脚本中修改）
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "http://10.0.226.101:8001"
DEFAULT_COMPANY = "徐工集团工程机械股份有限公司"

# ---------------------------------------------------------------------------
# 默认 Request 模板（依据 v2.0 开放API接口文档 §4.6.1）
# node_id 是路径参数，由脚本先调用搜索接口解析后拼到 URL 中。
# ---------------------------------------------------------------------------
DEFAULT_REQUEST: dict = {
    "depth": 1,
    "limit": 1000,
}


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api_label = "/api/v1/graph/expand/{node_id}"

    # ---- 解析目标节点 ----
    resolved = resolve_company_node(base_url, company)
    node_id = resolved.get("nodeId", "")
    if not node_id:
        save_result("02_expand.json", {
            "error": "未找到可展开节点",
            "company": company,
            "resolution": resolved,
        })
        print_row({"api": api_label, "statusCode": None, "isJson": True, "conclusion": "未找到可展开节点"})
        return 1

    encoded_id = urllib.parse.quote(node_id, safe="")
    api = f"/api/v1/graph/expand/{encoded_id}"

    # ---- 构建 Request Body ----
    # Body 只放 depth / limit 等字段；node_id 已经拼入路径。
    body = merge_request_body(DEFAULT_REQUEST, request_overrides)

    # ---- 调用 API ----
    result = call_json(base_url, "POST", api, body)
    response = result.get("response")

    # ---- 输出完整 API 生响应 ----
    save_result("02_expand.json", response)

    # ---- 校验 ----
    graph_payload = response if isinstance(response, dict) else {}
    triples = graph_payload.get("triples", []) if isinstance(graph_payload, dict) else []
    graph_ok = bool(
        result.get("statusCode") == 200
        and result.get("isJson")
        and isinstance(graph_payload.get("centerNode"), dict)
        and isinstance(graph_payload.get("nodes"), list)
        and isinstance(graph_payload.get("edges"), list)
        and ("subgraph" in graph_payload or isinstance(triples, list))
    )
    print_row({
        "api": api_label,
        "statusCode": result.get("statusCode"),
        "isJson": result.get("isJson"),
        "conclusion": "正常" if graph_ok else "异常/空结果",
    })
    return 0 if graph_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
