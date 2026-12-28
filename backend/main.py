"""资本市场风险协同监管与可信安全评测工具。

DRA-MA Architecture: Four-Layer Dynamic Reasoning & Multi-Agent Collaboration.

Usage:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Environment:
    RISK_DEMO_MODE=true   Rule-based demo analysis (default, no LLM required)
    RISK_DEMO_MODE=false  Full 5-agent LLM pipeline
"""

import logging
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv()

from fastapi import FastAPI

from api.middleware import setup_logging, setup_middleware
from api.router import create_routes
from dra_ma.orchestrator.engine import DRAEngine
from dra_ma.risk_engine import RiskAnalysisEngine

logger = logging.getLogger(__name__)

setup_logging()

app = FastAPI(title="资本市场风险协同监管与可信安全评测工具 API", version="0.3.0")


# ── 并发能力：扩容 anyio 默认线程池（40 → 200）──────────────────────
# 图谱/治理路由多为同步 def（FastAPI 放入线程池执行），重操作（Dify 分析、
# 三跳子图、事件子图等）单个请求占用线程数秒到数分钟；多人同时使用时
# 默认 40 线程很快耗尽，所有请求（含轻量列表查询）被迫排队。
# 注意：必须在事件循环内（startup 事件）才能获取 anyio 默认 limiter。
# 可用环境变量 ANYIO_THREAD_LIMIT 覆盖。
@app.on_event("startup")
async def _raise_anyio_thread_limiter() -> None:
    try:
        import anyio.to_thread

        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = int(os.getenv("ANYIO_THREAD_LIMIT", "200"))
        logger.info("anyio 默认线程池扩容至 %s", limiter.total_tokens)
    except Exception as exc:  # noqa: BLE001
        logger.warning("anyio 线程池扩容失败（保持默认 40）：%s", exc)


setup_middleware(app)

# ── Initialize optional MySQL connection pool ────────────────────────
from db import get_db, is_mysql_configured

if is_mysql_configured():
    try:
        _mysql = get_db()
        logger.info("MySQL client initialized (connection pool ready on first use).")
    except Exception as exc:
        _mysql = None
        logger.warning("MySQL initialization failed; auth/audit are unavailable: %s", exc)
else:
    _mysql = None
    logger.info(
        "MySQL features disabled (set MYSQL_ENABLED=true and MYSQL_PASSWORD to enable auth/audit)."
    )

demo_mode = os.getenv("RISK_DEMO_MODE", "true").lower() == "true"
kg_system = DRAEngine()
risk_engine = RiskAnalysisEngine(demo_mode=demo_mode)
create_routes(app, kg_system, risk_engine)
