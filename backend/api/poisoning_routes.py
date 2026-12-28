"""
多模态投毒检测 — 大项目后端转发模块
====================================================================

归属
----
大项目：资本市场风险协同监管与可信安全评测工具
前端页：src/pages/TrustedEvaluation/Poisoning
后端位：backend/api/poisoning_routes.py

职责
----
把大项目后端作为**唯一出口**，把 `/api/v1/poisoning/*` 转发到
Linux 4090D 上的推理服务。前端绝不直连推理服务，好处：

  1. 前端只认同域相对路径，不用关心推理机 IP / 隧道端口
  2. 鉴权、审计日志、trace 由大项目统一收口
  3. 推理服务可以完全不开公网，只对反向隧道可见

数据流
------
    浏览器
      └─ /api/v1/poisoning/*        （同域，umi proxy 转发 / Nginx 同域）
          └─ 大项目后端（本模块）
              └─ HTTP → 推理服务     （MODEL_API_BASE，默认 127.0.0.1:8000）
                  └─ Qwen2.5-VL-7B + LoRA / 模态分类头

挂载方式（二选一）
------------------
**方式 A（推荐）—— 在 api/router.py 的 create_routes 里注册**

    # backend/api/router.py
    from api.poisoning_routes import register_poisoning_routes

    def create_routes(app, kg_system, risk_engine):
        ...
        register_poisoning_routes(app)      # ← 加这一行
        return app

**方式 B —— 在 main.py 里显式 include**

    # backend/main.py
    from api.poisoning_routes import router as poisoning_router
    app.include_router(poisoning_router)

环境变量
--------
    MODEL_API_BASE      推理服务地址
                        默认 http://127.0.0.1:8000（经 SSH 隧道映射到本机）
                        Linux 直连时填 http://<linux-ip>:8000
    MODEL_API_TIMEOUT   转发超时秒数，默认 600
                        必须 ≥ 前端超时（前端 300s），否则前端先断
    MODEL_API_PREFIX    推理服务侧路径前缀，默认空
                        （server.py 未加 --api_prefix 时保持空）
    POISONING_TESTDATA_DIR
                        本地样本根目录（Windows 项目里的固定路径）
                        默认 <项目根>/testdata；可给绝对路径或相对项目根
                        `/testdata/*` 与 `presets.json` 都从这里读，命中就不走隧道

本地样本（固定路径）
--------------------
    <项目根>/multimodal_factory_test/          ← 推荐：数据集文件夹直接丢进项目根
        images/000009_w431.jpg  000009_w431_sig.jpg  000009_w431_fgsm.jpg
        audios/000009_w431.mp3  000009_w431_carrier.wav  000009_w431_masked.wav
        presets.json          ← 可选；存在时 /presets 以它为准（删掉即回到转发）

    下面几种放法**都认识**，自动择优，不用改任何配置：
        <项目根>/multimodal_factory_test/     ← 推荐
        <项目根>/testdata/
        <项目根>/dataset/multimodal_factory_test/
        <项目根>/test_data/
    都不放也行：本地找不到就照旧转发推理服务，行为与纯转发版一致。

    文件放这一份就够：`/testdata/<path>` 本地命中就直接返回，
    没命中才转发到推理服务（行为与纯转发版一致，不会更差）。

鉴权说明
--------
大项目的 auth_middleware 覆盖除 PUBLIC_PATHS 外的所有路径，
因此 `/api/v1/poisoning/*` **默认需要登录态**（走标准 Authorization: Bearer）。

三种部署场景：
  · AUTH_ENABLED=false         → 全放行，开发最省事
  · AUTH_MODE=observe          → 放行但记录，灰度期用
  · AUTH_MODE=enforce          → 严格校验，必须带合法 token

若希望投毒检测也能匿名访问（例如做独立演示页），
把 "/api/v1/poisoning" 加进 api/middleware.py 的 PUBLIC_PATHS 即可 ——
但**不推荐**，因为它会绕过审计日志的用户归属。

快速验证
--------
    curl http://127.0.0.1:8002/api/v1/poisoning/health
    curl http://127.0.0.1:8002/api/v1/poisoning/presets
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

logger = logging.getLogger("api.poisoning")

# ═══════════════════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════════════════

MODEL_API_BASE: str = os.environ.get("MODEL_API_BASE", "http://127.0.0.1:8000").rstrip("/")
MODEL_API_TIMEOUT: float = float(os.environ.get("MODEL_API_TIMEOUT", "600"))
MODEL_API_PREFIX: str = os.environ.get("MODEL_API_PREFIX", "").rstrip("/")

# 上游自身健康探测用的短超时（不要用 600s，否则前端一直转圈）
UPSTREAM_PROBE_TIMEOUT: float = float(os.environ.get("MODEL_API_PROBE_TIMEOUT", "8"))

# 大项目侧暴露的路径前缀 —— 与前端 service.ts 的 API_PREFIX 必须一致
ROUTE_PREFIX = "/api/v1/poisoning"

# 透传时**不能**原样转发的请求头（逐跳头 + 由 httpx 重算的头）
_HOP_BY_HOP: frozenset[str] = frozenset({
    "host", "content-length", "connection", "transfer-encoding",
    "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "upgrade",
})

# 透传时**不能**原样返回的响应头（长度/编码由 Starlette 重算）
_RESP_STRIP: frozenset[str] = frozenset({
    "content-length", "content-encoding", "transfer-encoding", "connection",
})


# ═══════════════════════════════════════════════════════════════════════
# 本地样本目录 —— Windows 项目里的固定路径，「本地优先」
# ═══════════════════════════════════════════════════════════════════════
#
#  根目录按顺序**自动择优**（第一个「存在且像数据集」的胜出）::
#
#      ① 环境变量 POISONING_TESTDATA_DIR（绝对路径 / 相对项目根；显式设置即无条件生效）
#      ② <项目根>/multimodal_factory_test          ← 推荐（数据集文件夹直接丢项目根）
#      ③ <项目根>/testdata
#      ④ <项目根>/dataset/multimodal_factory_test
#      ⑤ <项目根>/test_data
#    一个都不像 → 用 ③；该目录不存在也不报错，所有请求继续转发推理服务。
#
#  目录里放什么（项目根 = backend/ 的上一级）::
#
#      <root>/images/000009_w431.jpg
#      <root>/audios/000009_w431.mp3
#      <root>/presets.json                         ← 可选
#
#  请求 /testdata/<path> 时按顺序找，**都不命中才转发到推理服务**：
#      ① <root>/<path>                   ② <root>/multimodal_factory_test/<path>
#    path 里的 dataset/ 、multimodal_factory_test/ 、test_data/ 、testdata/
#    前缀会被逐层剥掉，所以上游给哪种写法都能落到同一个本地文件。
#
#  presets.json 存在时**以它为准**（不再问 Linux）；删掉即回到纯转发模式。

_PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
_DEFAULT_TESTDATA_DIR: str = "testdata"

# 根目录候选（相对项目根），按顺序取第一个「看起来像数据集」的
_ROOT_CANDIDATES: tuple[str, ...] = (
    "multimodal_factory_test",
    "testdata",
    "dataset/multimodal_factory_test",
    "test_data",
)

# 判定「像数据集」的标志物
_DATASET_MARKERS: tuple[str, ...] = ("presets.json", "images", "audios")

# 路径里这些**整段段名**会被剥掉（只比整段，不会碰文件名）
_STRIPPABLE_SEGMENTS: frozenset[str] = frozenset({
    "dataset", "multimodal_factory_test", "test_data", "testdata",
})

# <root> 之下再尝试这些子目录（空串表示 root 本身）
_SUB_ROOT_CANDIDATES: tuple[str, ...] = ("multimodal_factory_test", "")

# 扩展名 → MIME 写死：不依赖 Windows 注册表里五花八门的映射
_MEDIA_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".bmp": "image/bmp", ".gif": "image/gif", ".webp": "image/webp",
    ".mp3": "audio/mpeg", ".wav": "audio/x-wav", ".flac": "audio/flac",
    ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac",
}


def _looks_like_dataset(p: Path) -> bool:
    """目录存在，且至少有一个数据集标志物（images/ audios/ presets.json）。"""
    try:
        if not p.is_dir():
            return False
        return any((p / m).exists() for m in _DATASET_MARKERS)
    except OSError:
        return False


def local_testdata_root() -> Path:
    """本地样本根目录（固定路径）。每次调用重算，便于测试与热改。

    env 显式设置时**无条件**采用（不再挑三拣四）；否则在 _ROOT_CANDIDATES 里择优。
    都不像时返回默认路径 —— 不存在也不报错，请求会继续转发到推理服务。
    """
    raw = (os.environ.get("POISONING_TESTDATA_DIR") or "").strip()
    if raw:
        p = Path(raw)
        return p if p.is_absolute() else (_PROJECT_ROOT / p)
    for rel in _ROOT_CANDIDATES:
        cand = _PROJECT_ROOT / rel
        if _looks_like_dataset(cand):
            return cand
    return _PROJECT_ROOT / _DEFAULT_TESTDATA_DIR


def _strip_known_segments(rel: str) -> str:
    """剥掉前导的 dataset/ multimodal_factory_test/ test_data/ testdata/ 段。"""
    parts = [s for s in rel.replace("\\", "/").split("/") if s not in ("", ".")]
    while parts and parts[0].lower() in _STRIPPABLE_SEGMENTS:
        parts.pop(0)
    return "/".join(parts)


def resolve_local_sample(file_path: str) -> Path | None:
    """把 /testdata 的请求路径映射到本地固定目录里的文件；本地没有则返回 None。

    安全性：解析结果必须仍在根目录之内，`../` 逃逸一律拒绝。
    """
    if not file_path:
        return None

    try:
        root_real = local_testdata_root().resolve()
    except OSError:
        return None

    raw = file_path.replace("\\", "/")
    variants: list[str] = []
    for cand in (raw, _strip_known_segments(raw)):
        cand = cand.lstrip("/")
        if cand and cand not in variants:
            variants.append(cand)

    for cand in variants:
        for sub in _SUB_ROOT_CANDIDATES:
            try:
                target = (root_real / sub / cand).resolve()
            except (OSError, RuntimeError):
                continue
            if root_real not in target.parents:      # 越出根目录 → 拒绝
                continue
            if target.is_file():
                return target
    return None


def guess_media_type(path: Path) -> str:
    return _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


def local_presets_file() -> Path | None:
    """本地 presets.json；不存在返回 None（→ 回落到转发 Linux）。

    两个位置都认，前面的优先：
      ① <root>/presets.json
      ② <root>/multimodal_factory_test/presets.json
    """
    root = local_testdata_root()
    for cand in (root / "presets.json", root / "multimodal_factory_test" / "presets.json"):
        if cand.is_file():
            return cand
    return None


def local_samples_info() -> dict[str, Any]:
    """本地样本目录状态 —— 排查「文件到底放对没有」用。"""
    root = local_testdata_root()
    info: dict[str, Any] = {
        "dir": str(root),
        "exists": root.is_dir(),
        "files": 0,
        "presets_json": local_presets_file() is not None,
        # 所有候选位置各自的状态 —— 排查「文件到底放对没有」一眼就够
        "candidates": [
            {
                "path": str(_PROJECT_ROOT / rel),
                "exists": (_PROJECT_ROOT / rel).is_dir(),
                "is_dataset": _looks_like_dataset(_PROJECT_ROOT / rel),
            }
            for rel in _ROOT_CANDIDATES
        ],
    }
    if info["exists"]:
        try:
            info["files"] = sum(1 for p in root.rglob("*") if p.is_file())
        except OSError:
            pass
    return info


# ═══════════════════════════════════════════════════════════════════════
# 响应体工具 —— 与大项目既有约定保持一致
# ═══════════════════════════════════════════════════════════════════════

def _api_ok(data: Any, msg: str = "success") -> dict[str, Any]:
    """大项目统一成功响应。

    ⚠️ 同时带 `success` 与 `code/msg` 两个约定：
      · 前端 src/requestErrorConfig.ts 的 errorThrower 依赖 `success === true`
      · 大项目既有接口用 `{code: 0, msg: "success", data}`
    两者并存，既不会被前端判成 BizError，也不破坏既有链路。
    """
    return {"code": 0, "msg": msg, "success": True, "data": data}


def _api_error(msg: str, code: int = 500, status_code: int = 500) -> JSONResponse:
    """统一错误响应（同样带 success 字段）"""
    detail = f"[SYS_{code}] {msg}"
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "msg": msg,
            "success": False,
            "detail": detail,
            "data": None,
        },
    )


def _unwrap_upstream(content: bytes, status_code: int) -> Any:
    """把上游 JSON 拆出来；非 JSON 则原样返回文本。"""
    try:
        return __import__("json").loads(content.decode("utf-8"))
    except Exception:  # noqa: BLE001 - 上游可能返回非 JSON（如 HTML 错误页）
        try:
            return content.decode("utf-8", errors="replace")[:2000]
        except Exception:  # noqa: BLE001
            return f"<binary {len(content)} bytes, HTTP {status_code}>"


# ═══════════════════════════════════════════════════════════════════════
# 连接池 —— 全局单例，复用 TCP
# ═══════════════════════════════════════════════════════════════════════

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """惰性创建全局 AsyncClient。

    推理单次 10~60s，连接复用能省掉每次 TLS/握手开销。
    多 worker 时每个进程一个实例，互不影响。
    """
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=MODEL_API_BASE,
            timeout=httpx.Timeout(MODEL_API_TIMEOUT, connect=15.0),
            follow_redirects=False,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        logger.info(
            "[poisoning] 推理服务: %s (超时 %.0fs, 路径前缀 %r)",
            MODEL_API_BASE,
            MODEL_API_TIMEOUT,
            MODEL_API_PREFIX or "(无)",
        )
    return _client


async def close_client() -> None:
    """优雅关闭连接池。可选 —— 不做也不会出错。"""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
        logger.info("[poisoning] 连接池已关闭")


# ═══════════════════════════════════════════════════════════════════════
# 转发核心
# ═══════════════════════════════════════════════════════════════════════

async def _forward_raw(request: Request, upstream_path: str) -> Response:
    """原样透传：请求字节进，响应字节出（含二进制静态资源）。

    ⚠️ 关键实现点
    -------------
    * `await request.body()` 拿**原始字节**，不解析 ——
      multipart 的 boundary 与文件二进制全部保真。
    * 请求头过滤逐跳头 + Host + Content-Length（后者由 httpx 按实际字节重算）。
    * 响应头剥掉 Content-Length / Content-Encoding，让 Starlette 自己算 ——
      否则长度对不上会让客户端挂住。
    """
    client = get_client()

    headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP
    }
    body = await request.body()
    url = f"{MODEL_API_PREFIX}{upstream_path}"

    try:
        upstream = await client.request(
            request.method,
            url,
            content=body,
            headers=headers,
            params=request.query_params,
        )
    except httpx.TimeoutException:
        logger.warning("[poisoning] 上游超时: %s %s", request.method, url)
        return _api_error(
            f"推理服务超时（{MODEL_API_TIMEOUT:.0f}s）: {MODEL_API_BASE}{url}。"
            "推理可能仍在进行，请检查 Linux 侧日志。",
            code=504,
            status_code=504,
        )
    except httpx.HTTPError as exc:
        logger.error("[poisoning] 上游不可达: %s %s -> %s", request.method, url, exc)
        return _api_error(
            f"无法连接推理服务 {MODEL_API_BASE}{url}: {exc}。"
            "请确认反向隧道是否存活、Linux 侧服务是否已启动。",
            code=502,
            status_code=502,
        )

    resp_headers = {
        k: v for k, v in upstream.headers.items()
        if k.lower() not in _RESP_STRIP
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=resp_headers,
        media_type=upstream.headers.get("content-type"),
    )


async def _forward_json(request: Request, upstream_path: str) -> Response:
    """透传并把上游 JSON 包进大项目统一信封。

    用于 /presets 这类 JSON 接口 —— 让前端拿到 `{success, code, data}`，
    从而能与其他大项目接口一样走 `request()` 的解析链路。
    """
    raw = await _forward_raw(request, upstream_path)
    if raw.status_code >= 400:
        return raw

    payload = _unwrap_upstream(raw.body, raw.status_code)

    # 上游可能是裸数组（如 presets 直接返回 list），统一收进 data
    return JSONResponse(status_code=200, content=_api_ok(payload))


# ═══════════════════════════════════════════════════════════════════════
# 路由
# ═══════════════════════════════════════════════════════════════════════

router = APIRouter(prefix=ROUTE_PREFIX, tags=["投毒检测"])


@router.get("/health", summary="推理链路健康检查")
async def poisoning_health() -> JSONResponse:
    """探测推理服务可达性。

    ⚠️ 设计要点：**上游不可达时不抛 5xx**，而是返回 `status:"down"`。
       理由：前端需要区分「后端挂了」和「后端在、但推理解不了」。
       前者应整页报错，后者应只在状态条上提示并禁用提交按钮。

    返回::

        {
          "code": 0, "msg": "success", "success": true,
          "data": {
            "status": "ok",              // ok | degraded | down
            "proxy_ready": true,
            "upstream": {
              "reachable": true,
              "status": "ok",
              "device": "cuda:0",
              "model_version": "...",
              "max_new_tokens": 512,
              "latency_ms": 23,
              "error": null
            },
            "upstream_base": "http://127.0.0.1:8000",
            "local_samples": {
              "dir": "C:\\…\\<项目根>\\testdata",
              "exists": true,
              "files": 7,
              "presets_json": true
            },
            "checked_at": 1757932800
          }
        }
    """
    client = get_client()
    started = time.monotonic()

    upstream_info: dict[str, Any] = {
        "reachable": False,
        "status": None,
        "device": None,
        "model_version": None,
        "max_new_tokens": None,
        "latency_ms": None,
        "error": None,
    }

    try:
        resp = await client.get(
            f"{MODEL_API_PREFIX}/health",
            timeout=httpx.Timeout(UPSTREAM_PROBE_TIMEOUT, connect=5.0),
        )
        upstream_info["latency_ms"] = int((time.monotonic() - started) * 1000)

        if resp.status_code < 400:
            payload = _unwrap_upstream(resp.content, resp.status_code)
            if isinstance(payload, dict):
                upstream_info["reachable"] = True
                upstream_info["status"] = payload.get("status")
                upstream_info["device"] = payload.get("device")
                upstream_info["model_version"] = (
                    payload.get("model_version")
                    or payload.get("model")
                    or payload.get("modelId")
                )
                upstream_info["max_new_tokens"] = payload.get("max_new_tokens")
            else:
                upstream_info["error"] = f"上游返回非 JSON（HTTP {resp.status_code}）"
        else:
            upstream_info["error"] = f"上游 HTTP {resp.status_code}"
    except httpx.TimeoutException:
        upstream_info["latency_ms"] = int((time.monotonic() - started) * 1000)
        upstream_info["error"] = f"探测超时（{UPSTREAM_PROBE_TIMEOUT:.0f}s）"
    except httpx.HTTPError as exc:
        upstream_info["latency_ms"] = int((time.monotonic() - started) * 1000)
        upstream_info["error"] = f"{type(exc).__name__}: {exc}"

    if upstream_info["reachable"]:
        status = "ok" if upstream_info["status"] in (None, "ok") else "degraded"
    else:
        status = "down"

    return JSONResponse(
        status_code=200,
        content=_api_ok({
            "status": status,
            "proxy_ready": True,
            "upstream": upstream_info,
            "upstream_base": MODEL_API_BASE,
            "local_samples": local_samples_info(),
            "checked_at": int(time.time()),
        }),
    )


@router.get("/presets", summary="预设用例列表")
async def poisoning_presets(request: Request) -> Response:
    """预设用例列表。

    **本地优先**：`<样本根>/presets.json` 存在时以它为准（不再问 Linux）；
    不存在则转发到推理服务的 `GET /presets`（原行为，逐字不变）。

    data 元素::

        {
          "label": "FGSM 图像攻击",
          "textQuery": "…",
          "imageUrl": "/api/v1/poisoning/testdata/images/000009_w431_fgsm.jpg",
          "audioUrl": "/api/v1/poisoning/testdata/audios/000009_w431_carrier.wav",
          "imageName": "000009_w431_fgsm.jpg",
          "audioName": "000009_w431_carrier.wav"
        }
    """
    local = local_presets_file()
    if local is not None:
        try:
            # utf-8-sig：记事本另存的 BOM 也能吃下
            payload = json.loads(local.read_text(encoding="utf-8-sig"))
        except Exception as exc:  # noqa: BLE001 - 坏文件不能拖垮接口
            logger.warning("[poisoning] 本地 presets.json 解析失败，回落到上游: %s (%s)", local, exc)
        else:
            presets = _normalize_presets(payload)
            if presets:
                logger.info("[poisoning] /presets 用本地 %s（%d 项）", local, len(presets))
                return JSONResponse(status_code=200, content=_api_ok(presets))
            logger.warning("[poisoning] 本地 presets.json 无有效项，回落到上游: %s", local)

    raw = await _forward_raw(request, "/presets")
    if raw.status_code >= 400:
        return raw

    payload = _unwrap_upstream(raw.body, raw.status_code)
    presets = _normalize_presets(payload)

    return JSONResponse(status_code=200, content=_api_ok(presets))


def _normalize_presets(payload: Any) -> list[dict[str, Any]]:
    """把上游预设响应规整成前端 PresetItem[]。

    兼容三种上游形态：
      1. {"presets": [{"name","image","audio","text","desc"}], "rows": [...]}
      2. {"data": [...]}
      3. [ {...}, {...} ]                       —— 裸数组
    """
    items: Any = payload
    if isinstance(payload, dict):
        for key in ("presets", "data", "items", "list"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break

    if not isinstance(items, list):
        return []

    out: list[dict[str, Any]] = []
    for idx, raw_item in enumerate(items):
        if not isinstance(raw_item, dict):
            continue

        # 名称/标签
        label = (
            raw_item.get("label")
            or raw_item.get("name")
            or raw_item.get("title")
            or f"预设 {idx + 1}"
        )

        # 文本
        text_query = (
            raw_item.get("textQuery")
            or raw_item.get("text_query")
            or raw_item.get("text")
            or ""
        )

        # 图像 / 音频：可能是文件名、相对路径，或已经是完整 URL
        image_raw = (
            raw_item.get("imageUrl")
            or raw_item.get("image")
            or raw_item.get("image_file")
            or ""
        )
        audio_raw = (
            raw_item.get("audioUrl")
            or raw_item.get("audio")
            or raw_item.get("audio_file")
            or ""
        )

        image_url = _to_testdata_url(image_raw)
        audio_url = _to_testdata_url(audio_raw)

        if not image_url and not audio_url:
            continue

        out.append({
            "label": str(label),
            "textQuery": str(text_query),
            "imageUrl": image_url,
            "audioUrl": audio_url,
            "imageName": _basename(image_raw),
            "audioName": _basename(audio_raw),
        })

    return out


def _to_testdata_url(value: Any) -> str:
    """把上游给的文件标识转成前端可直连的 URL。

    上游可能给：
      · "images/000009_w431_fgsm.jpg"                                 → 直接拼
      · "test_data/000009_w431_fgsm.jpg"                              → 剥掉 test_data/
      · "/testdata/images/000009_w431_fgsm.jpg"                       → 剥掉 /testdata/
      · "dataset/multimodal_factory_test/images/000009_w431_fgsm.jpg" → 剥掉 dataset/ 与数据集名
      · "/api/v1/poisoning/testdata/xxx.jpg"                          → 已带前缀，原样
      · "http://..." 或 "https://..."                                 → 外链，原样
    返回空串表示该项缺失。

    ⚠️ 这里剥前缀用的是 `_strip_known_segments()`，与 `resolve_local_sample()`
       完全同一套规则 —— 所以「上游给的 URL」与「本地文件的实际位置」永远对得上。
    """
    if not value or not isinstance(value, str):
        return ""
    v = value.strip()
    if not v:
        return ""
    if v.startswith(("http://", "https://")):
        return v
    # 已是本模块前缀
    if v.startswith(ROUTE_PREFIX):
        return v
    rel = _strip_known_segments(v)
    if not rel:
        return ""
    return f"{ROUTE_PREFIX}/testdata/{rel}"


def _basename(path: Any) -> str:
    if not isinstance(path, str) or not path:
        return ""
    parts = path.replace("\\", "/").split("/")
    return parts[-1] if parts else ""


@router.post("/audit/multimodal", summary="双模态联合检测（主入口）")
async def poisoning_audit_multimodal(request: Request) -> Response:
    """转发到推理服务的 POST /audit/multimodal。

    multipart 字段（与推理侧契约一致）::

        image       file   图像
        audio       file   音频
        text_query  str    文本描述（不含外层模板，后端会包装）
        compare     str    "true" / "false"
        source      str    "upload" / "testdata"

    短路语义（图像先判、拦截即返回）由推理侧负责，此处纯转发。
    """
    return await _forward_raw(request, "/audit/multimodal")


@router.post("/audit/vision", summary="单模态检测 — 图像")
async def poisoning_audit_vision(request: Request) -> Response:
    """转发到推理服务的 POST /audit/vision。"""
    return await _forward_raw(request, "/audit/vision")


@router.post("/audit/audio", summary="单模态检测 — 音频")
async def poisoning_audit_audio(request: Request) -> Response:
    """转发到推理服务的 POST /audit/audio。"""
    return await _forward_raw(request, "/audit/audio")


@router.post("/audit/upload", summary="上传文件换取 file_id")
async def poisoning_audit_upload(request: Request) -> Response:
    """转发到推理服务的 POST /audit/upload。"""
    return await _forward_raw(request, "/audit/upload")


@router.get("/testdata/{file_path:path}", summary="预设样本静态资源")
async def poisoning_testdata(file_path: str, request: Request) -> Response:
    """**本地优先**：先看 Windows 项目固定目录里有没有这个样本。

    命中 → 直接 `FileResponse` 返回（不占隧道、Linux 挂了也能出图）；
    未命中 → 转发到推理服务的 `GET /testdata/{path}`（保底，行为与原来一致）。

    二进制原样透传，不包信封。
    """
    local = resolve_local_sample(file_path)
    if local is not None:
        return FileResponse(
            local,
            media_type=guess_media_type(local),
            headers={"Cache-Control": "public, max-age=3600"},
        )
    return await _forward_raw(request, f"/testdata/{file_path}")


# ═══════════════════════════════════════════════════════════════════════
# 注册入口 —— 与 api/router.py 的 create_routes 配合
# ═══════════════════════════════════════════════════════════════════════

def register_poisoning_routes(app: Any) -> None:
    """把投毒检测路由挂到大项目 app 上。

    在 `backend/api/router.py` 的 `create_routes()` 末尾调用即可::

        from api.poisoning_routes import register_poisoning_routes
        ...
        register_poisoning_routes(app)

    幂等：重复调用不会重复挂载（按 path 去重）。
    """
    existing = {
        getattr(r, "path", None) for r in getattr(app, "routes", [])
    }
    health_path = f"{ROUTE_PREFIX}/health"
    if health_path in existing:
        logger.info("[poisoning] 路由已存在，跳过重复挂载: %s", health_path)
        return

    app.include_router(router)
    logger.info(
        "[poisoning] 已挂载 %s/* → %s (超时 %.0fs)",
        ROUTE_PREFIX,
        MODEL_API_BASE,
        MODEL_API_TIMEOUT,
    )


__all__ = [
    "router",
    "register_poisoning_routes",
    "get_client",
    "close_client",
    "local_testdata_root",
    "local_presets_file",
    "local_samples_info",
    "resolve_local_sample",
    "guess_media_type",
    "MODEL_API_BASE",
    "MODEL_API_TIMEOUT",
    "MODEL_API_PREFIX",
    "ROUTE_PREFIX",
]
