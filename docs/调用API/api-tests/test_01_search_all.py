"""关键字检索 API 测试 — POST /api/v1/graph/search-all（doc §4）"""

from __future__ import annotations

from api_test_common import (
    call_json,
    merge_request_body,
    parse_args,
    print_row,
    save_result,
)

# ---------------------------------------------------------------------------
# 默认连接与查询配置（可直接在脚本中修改）
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "http://10.0.226.101:8001"
DEFAULT_COMPANY = "徐工集团工程机械股份有限公司"

# ---------------------------------------------------------------------------
# 默认 Request 模板（依据 v2.0 开放API接口文档 §4.2）
# 文档最简请求只需要 query；depth、limit、type 为常用可选字段。
# 可直接在脚本中修改，命令行 JSON 可覆盖任意字段。
# ---------------------------------------------------------------------------
DEFAULT_REQUEST: dict = {
    "query": DEFAULT_COMPANY,
    "depth": 1,
    "limit": 1000,
    "type": "all",
}


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/v1/graph/search-all"

    # ---- 构建 Request Body ----
    # 以 DEFAULT_REQUEST 为基础，命令行传入的 request_overrides 可覆盖任意字段。
    body = merge_request_body(DEFAULT_REQUEST, request_overrides)
    if request_overrides is None or "query" not in request_overrides:
        body["query"] = company

    # ---- 调用 API ----
    result = call_json(base_url, "POST", api, body)
    response = result.get("response")

    # ---- 输出完整 API 生响应 ----
    save_result("01_search_all.json", response)

    # ---- 校验 ----
    graph_payload = response if isinstance(response, dict) else {}
    triples = graph_payload.get("triples", []) if isinstance(graph_payload, dict) else []
    graph_ok = bool(
        result.get("statusCode") == 200
        and result.get("isJson")
        and isinstance(graph_payload.get("matchedNodes"), list)
        and isinstance(graph_payload.get("nodes"), list)
        and isinstance(graph_payload.get("edges"), list)
        and isinstance(triples, list)
    )
    print_row({
        "api": api,
        "statusCode": result.get("statusCode"),
        "isJson": result.get("isJson"),
        "conclusion": "正常" if graph_ok else "异常/空结果",
    })
    return 0 if graph_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
