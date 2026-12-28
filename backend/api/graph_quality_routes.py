"""Knowledge-graph quality evaluation API routes.

Evaluates the event-logic knowledge graph on four dimensions —
completeness, consistency, accuracy and timeliness — using live
aggregation queries against Neo4j, and produces quality scores,
dimension details, evaluation reports and historical snapshots.

All endpoints reuse the unified Neo4jClient and the shared graph
statistics collector from graph_routes.
"""

import json
import logging
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from core.database import Neo4jClient
from core.tracing import get_trace_id

logger = logging.getLogger("api.graph-quality")

router = APIRouter(prefix="/api/v1/graph/quality", tags=["graph-quality"])

# Lazy-init on first use — shares the same driver as the DRA-MA pipeline
_db: Neo4jClient | None = None


def _client() -> Neo4jClient:
    global _db
    if _db is None:
        _db = Neo4jClient.from_env()
    return _db


# ── Constants ───────────────────────────────────────────────────────

_SNAPSHOT_DIR = (
    Path(__file__).resolve().parents[1] / "kg_outputs" / "quality_snapshots"
)

DIMENSION_DEFS: dict[str, dict] = {
    "completeness": {
        "code": "completeness",
        "name": "完整性",
        "description": "衡量图谱中实体、关系与层级结构的覆盖完备程度。",
        "weight": 0.30,
    },
    "consistency": {
        "code": "consistency",
        "name": "一致性",
        "description": "衡量节点标签、层级归属与跨层关系的规范一致程度。",
        "weight": 0.30,
    },
    "accuracy": {
        "code": "accuracy",
        "name": "准确性",
        "description": "衡量节点属性填充质量、重复情况与图谱连通程度。",
        "weight": 0.25,
    },
    "timeliness": {
        "code": "timeliness",
        "name": "时效性",
        "description": "衡量图谱数据的时间信息覆盖与更新新鲜程度。",
        "weight": 0.15,
    },
}

# Timestamp-like property keys used for timeliness evaluation.
# (Confirmed present in the live KG: updated_at / TIME_ANCHOR / 标准化时间.
# Extra keys are harmless — missing properties simply evaluate to null.)
_TIME_PROP_KEYS = (
    "updated_at", "update_time", "created_at", "create_time",
    "pub_date", "publish_date", "event_date", "effective_date",
    "announcement_date", "punish_date",
    "TIME_ANCHOR", "标准化时间",
)

# Name-like property keys used for entity-name completeness.
_NAME_PROP_KEYS = (
    "name", "COMPANY_NM", "PERSON_NM", "SECURITY_NM", "title", "text",
)

_quality_cache: dict = {"expires_at": 0.0, "data": None}
_QUALITY_CACHE_TTL_SECONDS = 300.0  # 5 min — avoid full-DB scans on every page load


def _score_grade(total_score: float) -> str:
    if total_score >= 90:
        return "优秀"
    if total_score >= 80:
        return "良好"
    if total_score >= 70:
        return "中等"
    if total_score >= 60:
        return "及格"
    return "待改进"


def _safe_ratio(numerator, denominator) -> float:
    """Ratio with zero-division guard, kept in [0, 1]."""
    if not denominator:
        return 0.0
    value = numerator / denominator
    return max(0.0, min(1.0, float(value)))


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


# ── Raw metric collection (live Neo4j aggregation) ──────────────────

def _collect_quality_metrics(force: bool = False) -> dict:
    """Compute raw quality metrics from live Neo4j aggregations.

    Cached briefly because the overview / dimensions / report endpoints
    are usually requested together by the frontend page.
    """
    now = time.monotonic()
    cached = _quality_cache.get("data")
    if (
        not force
        and isinstance(cached, dict)
        and now < float(_quality_cache.get("expires_at", 0.0))
    ):
        return cached

    from api.graph_routes import (  # local import avoids circular wiring
        ALLOWED_LAYER_TRANSITIONS,
        LAYER_BUSINESS_LABELS,
        LAYER_MARKER_LABELS,
        _collect_graph_statistics,
    )

    client = _client()
    metrics: dict = {"collected_at": datetime.now(timezone.utc).isoformat()}

    # ── Node-level aggregation ──────────────────────────────────────
    name_checks = " OR ".join(f"props['{key}'] IS NOT NULL" for key in _NAME_PROP_KEYS)
    node_query = f"""
    MATCH (n)
    WITH labels(n) AS node_labels, properties(n) AS props
    RETURN
      count(*) AS total_nodes,
      sum(CASE WHEN {name_checks} THEN 1 ELSE 0 END) AS with_name,
      sum(CASE WHEN any(l IN node_labels WHERE l IN $business_labels OR l IN $marker_labels)
               THEN 1 ELSE 0 END) AS with_standard_label,
      sum(CASE WHEN size(keys(props)) >= 2 THEN 1 ELSE 0 END) AS with_enough_props,
      sum(size(keys(props))) AS prop_total
    """
    node_records, _ = client.execute_read_with_summary(
        node_query,
        {
            "business_labels": LAYER_BUSINESS_LABELS,
            "marker_labels": sorted(LAYER_MARKER_LABELS),
        },
        timeout_seconds=60.0,
    )
    if node_records:
        record = node_records[0]
        metrics["total_nodes"] = int(record.get("total_nodes", 0))
        metrics["nodes_with_name"] = int(record.get("with_name", 0))
        metrics["nodes_with_standard_label"] = int(record.get("with_standard_label", 0))
        metrics["nodes_with_enough_props"] = int(record.get("with_enough_props", 0))
        metrics["prop_total"] = int(record.get("prop_total", 0))
    else:
        metrics["total_nodes"] = 0

    # ── Isolated nodes (no relationships at all) ────────────────────
    isolated_records, _ = client.execute_read_with_summary(
        "MATCH (n) WHERE NOT (n)--() RETURN count(*) AS isolated",
        timeout_seconds=60.0,
    )
    metrics["isolated_nodes"] = (
        int(isolated_records[0].get("isolated", 0)) if isolated_records else 0
    )

    # ── Duplicate nodes (same name appears more than once) ──────────
    name_coalesce = ", ".join(f"n.`{key}`" for key in _NAME_PROP_KEYS)
    dup_records, _ = client.execute_read_with_summary(
        f"""
        MATCH (n)
        WITH coalesce({name_coalesce}) AS nm
        WHERE nm IS NOT NULL
        WITH toLower(toString(nm)) AS nm, count(*) AS cnt
        WHERE cnt > 1
        RETURN count(*) AS dup_groups, sum(cnt) AS dup_nodes
        """,
        timeout_seconds=60.0,
    )
    if dup_records:
        metrics["duplicate_groups"] = int(dup_records[0].get("dup_groups", 0))
        metrics["duplicate_nodes"] = int(dup_records[0].get("dup_nodes", 0))
    else:
        metrics["duplicate_groups"] = 0
        metrics["duplicate_nodes"] = 0

    # ── Relationship-level aggregation ──────────────────────────────
    rel_records, _ = client.execute_read_with_summary(
        """
        MATCH ()-[r]->()
        WITH type(r) AS rel_type, properties(r) AS props
        RETURN
          count(*) AS total_rels,
          sum(CASE WHEN size(keys(props)) > 0 THEN 1 ELSE 0 END) AS rels_with_props,
          count(DISTINCT rel_type) AS rel_type_count
        """,
        timeout_seconds=120.0,
    )
    if rel_records:
        record = rel_records[0]
        metrics["total_rels"] = int(record.get("total_rels", 0))
        metrics["rels_with_props"] = int(record.get("rels_with_props", 0))
        metrics["rel_type_count"] = int(record.get("rel_type_count", 0))
    else:
        metrics["total_rels"] = 0
        metrics["rels_with_props"] = 0
        metrics["rel_type_count"] = 0

    # ── Timeliness aggregation ──────────────────────────────────────
    # Values may be empty strings, "未知", "2016-12", "2023-05-21" or full
    # ISO timestamps. The Neo4j instance in use does not evaluate `=~`
    # regexes reliably, so validity is checked with toIntegerOrNull(LEFT()).
    # PERIOD_INFO holds human-readable ranges ("2016 年 6 月至 2019 年 7 月")
    # and is deliberately excluded from the latest-timestamp computation.
    time_vals = ", ".join(f"n.`{key}`" for key in _TIME_PROP_KEYS)
    time_records, _ = client.execute_read_with_summary(
        f"""
        MATCH (n)
        WITH n, [v IN [{time_vals}]
                 WHERE v IS NOT NULL
                   AND toIntegerOrNull(LEFT(toString(v), 4)) IS NOT NULL
                   AND toIntegerOrNull(LEFT(toString(v), 4)) >= 1900
                   AND toIntegerOrNull(LEFT(toString(v), 4)) <= 2100
                 | toString(v)] AS times
        WITH size(times) > 0 AS has_time,
             reduce(s = '', t IN times | CASE WHEN t > s THEN t ELSE s END) AS node_max
        RETURN sum(CASE WHEN has_time THEN 1 ELSE 0 END) AS with_time,
               max(node_max) AS latest_ts
        """,
        timeout_seconds=90.0,
    )
    if time_records:
        metrics["nodes_with_time"] = int(time_records[0].get("with_time", 0))
        metrics["latest_ts"] = str(time_records[0].get("latest_ts") or "")
    else:
        metrics["nodes_with_time"] = 0
        metrics["latest_ts"] = ""

    # ── Layer statistics (classified nodes, cross-layer relations) ──
    layer_stats = _collect_graph_statistics()
    metrics["classified_nodes"] = int(layer_stats.get("classified_nodes", 0))
    metrics["unclassified_nodes"] = int(layer_stats.get("unclassified_nodes", 0))

    # Validity of cross-layer transitions against ALLOWED_LAYER_TRANSITIONS.
    valid_cross = 0
    invalid_cross = 0
    for key, cross in (layer_stats.get("cross_layer_rels") or {}).items():
        try:
            source, target = key.split("_to_")
        except ValueError:
            continue
        count = int(cross.get("count", 0))
        if source == target:
            continue
        if target in ALLOWED_LAYER_TRANSITIONS.get(source, set()):
            valid_cross += count
        else:
            invalid_cross += count
    metrics["valid_cross_rels"] = valid_cross
    metrics["invalid_cross_rels"] = invalid_cross

    metrics["active_layers"] = sum(
        1
        for layer in (layer_stats.get("layers") or [])
        if int(layer.get("node_count", 0)) > 0
    )

    # Layer-internal relationships (source layer == target layer).
    metrics["inner_layer_rels"] = sum(
        int(layer.get("rel_count", 0)) for layer in (layer_stats.get("layers") or [])
    )

    _quality_cache["data"] = metrics
    _quality_cache["expires_at"] = now + _QUALITY_CACHE_TTL_SECONDS
    return metrics


# ── Dimension scoring ───────────────────────────────────────────────

def _indicator(
    code: str,
    name: str,
    definition: str,
    formula: str,
    value: str,
    score: float,
    weight: float,
) -> dict:
    return {
        "code": code,
        "name": name,
        "definition": definition,
        "formula": formula,
        "value": value,
        "score": round(_clamp(score), 1),
        "weight": weight,
    }


def _evaluate_dimensions(metrics: dict) -> tuple[dict, float]:
    """Score the four quality dimensions from raw metrics."""
    total_nodes = max(int(metrics.get("total_nodes", 0)), 1)
    total_rels = max(int(metrics.get("total_rels", 0)), 1)

    # ── Completeness (30%) ──────────────────────────────────────────
    node_name_ratio = _safe_ratio(metrics.get("nodes_with_name", 0), metrics["total_nodes"])
    layer_coverage = _safe_ratio(metrics.get("active_layers", 0), 4)
    has_cross_layer = (
        metrics.get("valid_cross_rels", 0) + metrics.get("invalid_cross_rels", 0)
    ) > 0
    isolated_ratio = _safe_ratio(metrics.get("isolated_nodes", 0), metrics["total_nodes"])

    completeness_indicators = [
        _indicator(
            "node_name_completeness", "实体名称完整率",
            "拥有名称属性（name/企业名/人名/证券名等）的实体节点占全部节点的比例，"
            "反映实体标识的完整程度。",
            "有名称属性节点数 ÷ 节点总数",
            f"{node_name_ratio * 100:.2f}%",
            node_name_ratio * 100, 0.40,
        ),
        _indicator(
            "layer_coverage", "层级覆盖率",
            "主体/事件/特征/法规四层中有数据的分层比例，反映图谱结构覆盖面。",
            "非空分层数 ÷ 4",
            f"{metrics.get('active_layers', 0)} / 4",
            layer_coverage * 100, 0.30,
        ),
        _indicator(
            "cross_layer_connectivity", "跨层连通度",
            "存在跨层关系时反映事理传导链条的完整性；无跨层关系时为 0 分。",
            "跨层关系存在性（0 或 1）",
            "存在" if has_cross_layer else "缺失",
            100.0 if has_cross_layer else 0.0, 0.15,
        ),
        _indicator(
            "isolated_node_ratio", "孤立节点占比（反向）",
            "无任何关联关系的孤立实体占比，占比越低图谱关联越完整。",
            "1 − 孤立节点数 ÷ 节点总数",
            f"{round(isolated_ratio * 100, 1)}%",
            (1 - isolated_ratio) * 100, 0.15,
        ),
    ]
    completeness_score = sum(
        item["score"] * item["weight"] for item in completeness_indicators
    )

    # ── Consistency (30%) ───────────────────────────────────────────
    standard_label_ratio = _safe_ratio(
        metrics.get("nodes_with_standard_label", 0), metrics["total_nodes"]
    )
    layer_mapping_ratio = _safe_ratio(
        metrics.get("classified_nodes", 0), metrics["total_nodes"]
    )
    classified_rels = (
        metrics.get("valid_cross_rels", 0)
        + metrics.get("invalid_cross_rels", 0)
        + metrics.get("inner_layer_rels", 0)
    )
    rel_classified_ratio = _safe_ratio(classified_rels, metrics["total_rels"])
    transition_total = metrics.get("valid_cross_rels", 0) + metrics.get("invalid_cross_rels", 0)
    transition_valid_ratio = _safe_ratio(metrics.get("valid_cross_rels", 0), transition_total)

    consistency_indicators = [
        _indicator(
            "label_standardization", "标签规范率",
            "节点标签落入业务标签体系的比例，衡量实体类型标注的规范程度。",
            "标准标签节点数 ÷ 节点总数",
            f"{round(standard_label_ratio * 100, 1)}%",
            standard_label_ratio * 100, 0.35,
        ),
        _indicator(
            "layer_mapping_rate", "分层归属率",
            "可归入主体/事件/特征/法规四层的节点比例，衡量层级结构一致性。",
            "已分层节点数 ÷ 节点总数",
            f"{round(layer_mapping_ratio * 100, 1)}%",
            layer_mapping_ratio * 100, 0.30,
        ),
        _indicator(
            "relation_classification", "关系可归类率",
            "关系两端均属于标准分层的比例，衡量关系标注一致性。",
            "已归类关系数 ÷ 关系总数",
            f"{round(rel_classified_ratio * 100, 1)}%",
            rel_classified_ratio * 100, 0.20,
        ),
        _indicator(
            "transition_validity", "跨层传导合法率",
            "跨层关系符合事理传导方向约束的比例（主体→事件→特征→法规）。",
            "合法跨层关系数 ÷ 跨层关系总数",
            f"{round(transition_valid_ratio * 100, 1)}%",
            transition_valid_ratio * 100, 0.15,
        ),
    ]
    consistency_score = sum(
        item["score"] * item["weight"] for item in consistency_indicators
    )

    # ── Accuracy (25%) ───────────────────────────────────────────────
    enough_props_ratio = _safe_ratio(
        metrics.get("nodes_with_enough_props", 0), metrics["total_nodes"]
    )
    avg_props = metrics.get("prop_total", 0) / total_nodes
    duplicate_ratio = _safe_ratio(metrics.get("duplicate_nodes", 0), metrics["total_nodes"])
    connected_ratio = _safe_ratio(
        metrics["total_nodes"] - metrics.get("isolated_nodes", 0),
        metrics["total_nodes"],
    )

    accuracy_indicators = [
        _indicator(
            "key_property_fill", "关键属性填充率",
            "属性数不少于 2 个的节点比例，反映实体描述的翔实程度。",
            "属性数 ≥ 2 的节点数 ÷ 节点总数",
            f"{round(enough_props_ratio * 100, 1)}%",
            enough_props_ratio * 100, 0.40,
        ),
        _indicator(
            "duplicate_rate", "重名实体占比（反向）",
            "名称重复出现的实体占比，占比越低实体辨识越准确。",
            "1 − 重复节点数 ÷ 节点总数",
            f"{round(duplicate_ratio * 100, 1)}%",
            (1 - duplicate_ratio) * 100, 0.25,
        ),
        _indicator(
            "connectivity", "节点连通率",
            "至少拥有一条关系的节点比例，反映图谱关联密度。",
            "1 − 孤立节点数 ÷ 节点总数",
            f"{round(connected_ratio * 100, 1)}%",
            connected_ratio * 100, 0.20,
        ),
        _indicator(
            "property_richness", "属性丰富度",
            "节点平均属性数量，按 5 个属性为满分归一化。",
            "min(平均属性数 ÷ 5, 1)",
            f"{round(avg_props, 2)} 个/节点",
            _safe_ratio(avg_props, 5) * 100, 0.15,
        ),
    ]
    accuracy_score = sum(
        item["score"] * item["weight"] for item in accuracy_indicators
    )

    # ── Timeliness (15%) ─────────────────────────────────────────────
    time_coverage = _safe_ratio(metrics.get("nodes_with_time", 0), metrics["total_nodes"])
    latest_ts = metrics.get("latest_ts", "")
    freshness_score = _freshness_score(latest_ts)

    timeliness_indicators = [
        _indicator(
            "temporal_coverage", "时间信息覆盖率",
            "携带时间类属性的节点比例，反映图谱事件时间标注覆盖程度。",
            "含时间属性节点数 ÷ 节点总数",
            f"{time_coverage * 100:.2f}%（{metrics.get('nodes_with_time', 0)} 个节点）",
            time_coverage * 100, 0.60,
        ),
        _indicator(
            "freshness", "数据新鲜度",
            "根据图谱最新时间信息距今天数评分：7 天内 100 分，30 天内 90 分，"
            "90 天内 75 分，180 天内 60 分，365 天内 45 分，更久 30 分，无时间信息 0 分。",
            "最新时间信息距今间隔映射",
            latest_ts or "无时间信息",
            freshness_score, 0.40,
        ),
    ]
    timeliness_score = sum(
        item["score"] * item["weight"] for item in timeliness_indicators
    )

    dimensions = {
        "completeness": {
            "code": "completeness",
            "name": DIMENSION_DEFS["completeness"]["name"],
            "description": DIMENSION_DEFS["completeness"]["description"],
            "weight": DIMENSION_DEFS["completeness"]["weight"],
            "score": round(completeness_score, 1),
            "indicators": completeness_indicators,
        },
        "consistency": {
            "code": "consistency",
            "name": DIMENSION_DEFS["consistency"]["name"],
            "description": DIMENSION_DEFS["consistency"]["description"],
            "weight": DIMENSION_DEFS["consistency"]["weight"],
            "score": round(consistency_score, 1),
            "indicators": consistency_indicators,
        },
        "accuracy": {
            "code": "accuracy",
            "name": DIMENSION_DEFS["accuracy"]["name"],
            "description": DIMENSION_DEFS["accuracy"]["description"],
            "weight": DIMENSION_DEFS["accuracy"]["weight"],
            "score": round(accuracy_score, 1),
            "indicators": accuracy_indicators,
        },
        "timeliness": {
            "code": "timeliness",
            "name": DIMENSION_DEFS["timeliness"]["name"],
            "description": DIMENSION_DEFS["timeliness"]["description"],
            "weight": DIMENSION_DEFS["timeliness"]["weight"],
            "score": round(timeliness_score, 1),
            "indicators": timeliness_indicators,
        },
    }

    total_score = sum(
        dimensions[code]["score"] * DIMENSION_DEFS[code]["weight"]
        for code in DIMENSION_DEFS
    )
    return dimensions, round(total_score, 1)


def _freshness_score(latest_ts: str) -> float:
    """Map the latest timestamp found in the graph to a 0-100 score."""
    if not latest_ts:
        return 0.0
    text = latest_ts.strip()
    # Values like "未知" or "无" are not timestamps.
    if not text[:4].isdigit():
        return 0.0
    latest_dt = None
    try:
        iso = text.replace("Z", "+00:00")
        for fmt, token in (
            ("%Y-%m-%dT%H:%M:%S", iso[:19]),
            ("%Y-%m-%d", iso[:10]),
            ("%Y-%m", iso[:7]),
        ):
            try:
                latest_dt = datetime.strptime(token, fmt)
                break
            except ValueError:
                continue
        if latest_dt is None:
            return 0.0
        latest_dt = latest_dt.replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - latest_dt).days
        # Suspicious future timestamps are treated as stale/anomalous data.
        if days < -400:
            return 30.0
        days = max(days, 0)
        if days <= 7:
            return 100.0
        if days <= 30:
            return 90.0
        if days <= 90:
            return 75.0
        if days <= 180:
            return 60.0
        if days <= 365:
            return 45.0
        return 30.0
    except Exception:
        return 0.0


def _build_evaluation(force: bool = False) -> dict:
    """Full evaluation payload shared by overview / dimensions / report."""
    metrics = _collect_quality_metrics(force=force)
    dimensions, total_score = _evaluate_dimensions(metrics)
    return {
        "collected_at": metrics.get("collected_at"),
        "total_score": total_score,
        "grade": _score_grade(total_score),
        "dimensions": [
            {
                **dimensions[code],
                "weight_percent": round(DIMENSION_DEFS[code]["weight"] * 100, 0),
            }
            for code in ("completeness", "consistency", "accuracy", "timeliness")
        ],
        "summary": {
            "total_nodes": metrics.get("total_nodes", 0),
            "total_relationships": metrics.get("total_rels", 0),
            "classified_nodes": metrics.get("classified_nodes", 0),
            "active_layers": metrics.get("active_layers", 0),
            "rel_types": metrics.get("rel_type_count", 0),
            "isolated_nodes": metrics.get("isolated_nodes", 0),
            "duplicate_groups": metrics.get("duplicate_groups", 0),
            "nodes_with_time": metrics.get("nodes_with_time", 0),
            "latest_ts": metrics.get("latest_ts", ""),
        },
    }


# ── API endpoints ───────────────────────────────────────────────────

@router.get("/overview")
def get_quality_overview(
    force: bool = Query(False, description="Bypass cache and recompute."),
):
    """Return the overall quality score, grade and per-dimension scores."""
    try:
        return {"success": True, "data": _build_evaluation(force=force)}
    except Exception as e:
        logger.error(f"Quality overview error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"质量评价计算失败: {e}")


@router.get("/dimensions")
def get_quality_dimensions(
    force: bool = Query(False, description="Bypass cache and recompute."),
):
    """Return the full indicator system: definitions, formulas and scores."""
    try:
        evaluation = _build_evaluation(force=force)
        return {
            "success": True,
            "data": {
                "collected_at": evaluation["collected_at"],
                "total_score": evaluation["total_score"],
                "grade": evaluation["grade"],
                "dimensions": evaluation["dimensions"],
            },
        }
    except Exception as e:
        logger.error(f"Quality dimensions error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"质量指标体系计算失败: {e}")


@router.get("/history")
def get_quality_history():
    """Return saved evaluation snapshots, newest first."""
    try:
        items = []
        if _SNAPSHOT_DIR.exists():
            for path in sorted(_SNAPSHOT_DIR.glob("*.json"), reverse=True):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(payload, dict):
                        items.append(payload)
                except Exception:
                    logger.warning(f"Skip unreadable quality snapshot: {path}")
        return {"success": True, "data": {"items": items}}
    except Exception as e:
        logger.error(f"Quality history error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"历史评价记录读取失败: {e}")


@router.post("/snapshot")
def save_quality_snapshot():
    """Persist the current evaluation as a snapshot for trend analysis."""
    try:
        evaluation = _build_evaluation(force=True)
        _SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        saved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        snapshot = {
            "saved_at": saved_at,
            "total_score": evaluation["total_score"],
            "grade": evaluation["grade"],
            "dimension_scores": {
                d["code"]: d["score"] for d in evaluation["dimensions"]
            },
            "summary": evaluation["summary"],
        }
        (_SNAPSHOT_DIR / filename).write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return {"success": True, "data": snapshot}
    except Exception as e:
        logger.error(f"Quality snapshot error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"评价快照保存失败: {e}")


@router.get("/report")
def get_quality_report(
    force: bool = Query(False, description="Bypass cache and recompute."),
):
    """Generate a Markdown evaluation report for the knowledge graph."""
    try:
        evaluation = _build_evaluation(force=force)
        summary = evaluation["summary"]
        dimensions = evaluation["dimensions"]
        generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        lines: list[str] = []
        lines.append("# 事理知识图谱质量评价报告")
        lines.append("")
        lines.append(f"- 生成时间：{generated_at}")
        lines.append(f"- 数据采集时间：{evaluation['collected_at'] or '—'}")
        lines.append(f"- 综合质量评分：**{evaluation['total_score']} / 100**（{evaluation['grade']}）")
        lines.append("")
        lines.append("## 一、评价总览")
        lines.append("")
        lines.append("| 维度 | 权重 | 得分 |")
        lines.append("| --- | --- | --- |")
        for dim in dimensions:
            lines.append(
                f"| {dim['name']} | {dim['weight_percent']:.0f}% | {dim['score']:.1f} |"
            )
        lines.append("")
        lines.append("## 二、图谱基础统计")
        lines.append("")
        lines.append("| 指标 | 数值 |")
        lines.append("| --- | --- |")
        lines.append(f"| 节点总数 | {summary['total_nodes']} |")
        lines.append(f"| 关系总数 | {summary['total_relationships']} |")
        lines.append(f"| 已分层节点 | {summary['classified_nodes']} |")
        lines.append(f"| 活跃分层数 | {summary['active_layers']} / 4 |")
        lines.append(f"| 关系类型数 | {summary['rel_types']} |")
        lines.append(f"| 孤立节点 | {summary['isolated_nodes']} |")
        lines.append(f"| 重名分组 | {summary['duplicate_groups']} |")
        lines.append(f"| 含时间信息节点 | {summary['nodes_with_time']} |")
        lines.append(f"| 最新时间信息 | {summary['latest_ts'] or '无'} |")
        lines.append("")
        for dim in dimensions:
            lines.append(f"## {dim['name']}（{dim['weight_percent']:.0f}%）")
            lines.append("")
            lines.append(f"{dim['description']}")
            lines.append("")
            lines.append("| 指标 | 定义 | 计算口径 | 当前值 | 得分 | 权重 |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for item in dim["indicators"]:
                lines.append(
                    f"| {item['name']} | {item['definition']} | "
                    f"{item['formula']} | {item['value']} | "
                    f"{item['score']:.1f} | {int(item['weight'] * 100)}% |"
                )
            lines.append("")

        weak_items = [
            (dim["name"], item)
            for dim in dimensions
            for item in dim["indicators"]
            if item["score"] < 60
        ]
        lines.append("## 三、改进建议")
        lines.append("")
        if not weak_items:
            lines.append("当前各维度指标整体表现良好，建议持续跟踪评价趋势，保持数据质量。")
        else:
            for dim_name, item in weak_items[:8]:
                lines.append(f"- **{dim_name} · {item['name']}**（{item['score']:.1f} 分）："
                             f"{item['definition']}建议优先完善相关数据。")
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("*本报告由系统自动生成，数据来源于事理知识图谱实时统计。*")

        return {
            "success": True,
            "data": {
                "generated_at": generated_at,
                "markdown": "\n".join(lines),
                "total_score": evaluation["total_score"],
                "grade": evaluation["grade"],
            },
        }
    except Exception as e:
        logger.error(f"Quality report error: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"评价报告生成失败: {e}")
