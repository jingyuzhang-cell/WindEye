from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


# 统一输出到 调用API/output（api-tests 的上一级目录下的 output）
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"

# ---------------------------------------------------------------------------
# 默认 Request 模板（依据 v2.0 开放API接口文档 §4.2）
# 注意：具体默认值（base_url、company）已拆分到各测试脚本中，
#       此处仅保留作为参考模板，实际使用由各脚本的 DEFAULT_REQUEST 覆盖。
# ---------------------------------------------------------------------------
DEFAULT_REQUEST: dict[str, Any] = {
    "query": "",
    "depth": 1,
    "limit": 1000,
    "type": "all",
}


def load_request_config(raw: str) -> dict[str, Any]:
    """将命令行参数解析为 request 配置字典。

    支持两种形式：
    1) JSON 文件路径（以 .json 结尾或包含路径分隔符）
    2) 内联 JSON 字符串

    返回的字典会浅合并到各测试脚本自己的 DEFAULT_REQUEST 上。
    """
    raw = raw.strip()
    # 尝试当作文件路径
    path = Path(raw)
    if path.is_file():
        config = json.loads(path.read_text(encoding="utf-8"))
    elif raw.startswith("{") or raw.startswith("["):
        config = json.loads(raw)
    else:
        # 最后尝试当作文件名（仅文件名，在当前目录或 api-tests 目录查找）
        candidates = [
            Path(raw),
            Path(__file__).resolve().parent / raw,
        ]
        found = False
        for p in candidates:
            if p.is_file():
                config = json.loads(p.read_text(encoding="utf-8"))
                found = True
                break
        if not found:
            raise FileNotFoundError(f"找不到 request 配置文件: {raw}（搜索路径: {[str(p) for p in candidates]}）")

    if not isinstance(config, dict):
        raise TypeError(f"request 配置必须是 JSON 对象，实际类型: {type(config).__name__}")
    return config


def parse_args(default_base_url: str, default_company: str) -> tuple[str, str, dict[str, Any] | None]:
    """解析命令行参数。

    各测试脚本传入自己的默认值，不再依赖模块级常量。

    用法: python test_xx.py [base_url] [company|request_json]

    - 第 1 个参数: Base URL（默认使用调用者传入的 default_base_url）
    - 第 2 个参数:
        - 如果是 JSON 文件路径（.json）或 JSON 字符串（以 { 开头），则作为 request 配置加载
        - 否则视为公司名称（默认使用调用者传入的 default_company）
    - 第 3 个参数（可选）: 如果第 2 个参数是公司名称，则第 3 个参数可以是 request 配置

    Returns:
        (base_url, company, request_overrides | None)
    """
    base_url = sys.argv[1] if len(sys.argv) > 1 else default_base_url
    company = default_company
    request_overrides: dict[str, Any] | None = None

    if len(sys.argv) > 2:
        arg2 = sys.argv[2]
        # 判断是否为 JSON 配置
        if arg2.strip().startswith("{") or arg2.strip().endswith(".json"):
            request_overrides = load_request_config(arg2)
            # 如果 JSON 里有 query 字段，用它作为 company
            if "query" in request_overrides:
                company = str(request_overrides["query"])
        else:
            company = arg2
            # 第 3 个参数可以是 request 配置
            if len(sys.argv) > 3:
                request_overrides = load_request_config(sys.argv[3])

    return base_url.rstrip("/"), company, request_overrides


def call_json(
    base_url: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    status_code = None
    content_type = ""
    raw = ""
    error = None

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = int(resp.status)
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status_code = int(exc.code)
        content_type = exc.headers.get("Content-Type", "")
        raw = exc.read().decode("utf-8", errors="replace")
        error = str(exc)
    except Exception as exc:
        error = str(exc)

    parsed: Any = raw
    is_json = False
    if raw:
        try:
            parsed = json.loads(raw)
            is_json = True
        except Exception:
            is_json = False

    return {
        "url": url,
        "method": method,
        "path": path,
        "statusCode": status_code,
        "ok": bool(status_code is not None and 200 <= status_code < 300),
        "contentType": content_type,
        "isJson": is_json,
        "error": error,
        "requestBody": body,
        "response": parsed,
        "testedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def save_result(filename: str, payload: Any) -> Path:
    """将数据完整写入 调用API/output 下的单个 JSON 文件。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / filename
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(content, encoding="utf-8")
    return path


def node_name(node: dict[str, Any]) -> str:
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    return str(
        node.get("name")
        or node.get("label")
        or node.get("title")
        or props.get("name")
        or props.get("COMPANY_NM")
        or props.get("PERSON_NM")
        or ""
    )


def node_id(node: dict[str, Any]) -> str:
    return str(node.get("id") or node.get("element_id") or node.get("elementId") or "")


def merge_request_body(defaults: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    """浅合并 request body：用 overrides 中的键覆盖 defaults，返回新字典。

    使用示例::

        body = merge_request_body(
            {"query": "徐工", "depth": 1, "limit": 1000},
            {"depth": 3},  # 可通过命令行 JSON 配置传入
        )
        # → {"query": "徐工", "depth": 3, "limit": 1000}
    """
    merged = dict(defaults)
    if overrides:
        merged.update(overrides)
    return merged


def search_all_body(
    company: str,
    query: str | None = None,
    *,
    depth: int = 1,
    limit: int = 1000,
    node_limit: int | None = None,
    edge_limit: int | None = None,
    traversal_mode: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "query": query or company,
        "depth": depth,
        "limit": limit,
        "type": "all",
    }
    if node_limit is not None:
        body["nodeLimit"] = node_limit
    if edge_limit is not None:
        body["edgeLimit"] = edge_limit
    if traversal_mode:
        body["traversalMode"] = traversal_mode
    return body


def extract_nodes(response: Any) -> list[dict[str, Any]]:
    if not isinstance(response, dict):
        return []
    nodes: list[dict[str, Any]] = []
    for key in ("matchedNodes", "nodes"):
        value = response.get(key)
        if isinstance(value, list):
            nodes.extend(item for item in value if isinstance(item, dict))
    seen = set()
    unique = []
    for node in nodes:
        nid = node_id(node)
        if nid and nid not in seen:
            seen.add(nid)
            unique.append(node)
    return unique


def choose_company_node(company: str, nodes: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not nodes:
        return None

    def score(node: dict[str, Any]) -> tuple[int, int]:
        name = node_name(node)
        labels = " ".join(str(label) for label in node.get("labels", []))
        company_like = 1 if "COMPANY" in labels.upper() or "公司" in name else 0
        if name == company:
            return (100, company_like)
        if company in name or name in company:
            return (90, company_like)
        if "徐工集团工程机械股份有限公司" in name:
            return (80, company_like)
        if "徐工集团" in name:
            return (70, company_like)
        if "徐工" in name:
            return (60, company_like)
        return (0, company_like)

    ranked = sorted(nodes, key=score, reverse=True)
    return ranked[0]


def resolve_company_node(base_url: str, company: str) -> dict[str, Any]:
    attempts = []
    queries = [company, "徐工集团", "徐工"]
    for query in queries:
        body = search_all_body(company, query=query, depth=1)
        result = call_json(base_url, "POST", "/api/v1/graph/search-all", body)
        nodes = extract_nodes(result.get("response"))
        chosen = choose_company_node(company, nodes)
        attempts.append({
            "query": query,
            "statusCode": result.get("statusCode"),
            "isJson": result.get("isJson"),
            "nodeCount": len(nodes),
            "chosen": {
                "id": node_id(chosen) if chosen else "",
                "name": node_name(chosen) if chosen else "",
            },
        })
        if chosen and node_id(chosen):
            return {
                "node": chosen,
                "nodeId": node_id(chosen),
                "nodeName": node_name(chosen),
                "attempts": attempts,
            }
    return {"node": None, "nodeId": "", "nodeName": "", "attempts": attempts}


def conclusion(result: dict[str, Any], expected_status: int = 200) -> str:
    if result.get("statusCode") == expected_status and result.get("isJson"):
        return "正常" if 200 <= expected_status < 300 else "符合预期"
    if result.get("statusCode") == 404 and result.get("isJson"):
        return "路由未注册"
    if not result.get("isJson"):
        return "非 JSON 响应"
    return "异常"


def wrap_result(
    api: str,
    result: dict[str, Any],
    *,
    expected_status: int = 200,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "api": api,
        "expectedStatus": expected_status,
        "statusCode": result.get("statusCode"),
        "isJson": result.get("isJson"),
        "conclusion": conclusion(result, expected_status),
        "raw": result,
    }
    if extra:
        payload.update(extra)
    return payload


def print_row(payload: dict[str, Any]) -> None:
    is_json = "是" if payload.get("isJson") else "否"
    print(f"| `{payload['api']}` | {payload.get('statusCode')} | {is_json} | {payload.get('conclusion')} |")
