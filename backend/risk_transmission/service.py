"""Risk transmission algorithm adapted from ``PythonProject/.venv/main.py``.

The source data is now queried from Neo4j instead of an external JSON file.
The relationship graph is loaded lazily once and shared by all governance
requests.  The calculation remains deterministic:

* relationship types use named Neo4j relationship types with configured weights;
* predecessor risks are combined with ``1 - product(1 - risk * weight)``;
* entities whose value exceeds their threshold become seeds in the next round.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# ── Neo4j relationship type → (weight, is_reverse) ────────────────────
# Weights are ordered by credit-risk transmission intensity:
#   actual control (0.95) > guarantee (0.85) > executive/personnel (0.70)
#   > transaction (0.60) > co-occurrence (0.40)

NEO4J_RELATION_WEIGHTS: dict[str, tuple[float, bool]] = {
    # ── Strong credit linkage (≥ 0.80) ─────────────────────────────
    "CONTROLLER":      (0.95, False),   # ultimate controller
    "FRAUD":           (0.92, False),   # fraud
    "CONTROL":         (0.90, False),   # controlling stake
    "WARNING":         (0.90, False),   # early-warning signal
    "PUNISH":          (0.88, False),   # regulatory penalty
    "EXECUTED":        (0.88, False),   # enforcement action
    "GUARANTEE":       (0.85, False),   # guarantee / contingent liability
    "TRIGGERS":        (0.85, False),   # triggers
    "SUE":             (0.82, False),   # litigation
    "REGULATE":        (0.80, False),   # regulatory oversight
    "控制":            (0.90, False),
    "担保":            (0.85, False),
    "监管":            (0.80, False),
    "触发":            (0.85, False),
    "执行":            (0.85, False),

    # ── Medium credit linkage (0.55 – 0.79) ────────────────────────
    "WORK":            (0.72, False),   # employment (affects internal control)
    "LEGAL_PERSON":    (0.72, False),   # legal representative
    "EXECUTIVE":       (0.70, False),   # senior executive
    "MANAGER":         (0.70, False),   # management
    "TRUSTEE":         (0.68, False),   # trustee
    "TRANSACTION":     (0.65, False),   # related-party transaction
    "BRANCH":          (0.65, False),   # branch / subsidiary
    "ISSUE":           (0.62, False),   # issuance
    "INVEST":          (0.60, False),   # investment
    "COMPLIES_WITH":   (0.60, False),   # regulatory compliance obligation
    "COOPERATE":       (0.58, False),   # cooperation
    "JOINDER":         (0.55, False),   # participation
    "PARTICIPATE_IN":  (0.55, False),   # 事件驱动抽取：主体参与事件（公司↔事件）
    "SERVE":           (0.55, False),   # service relationship
    "任职":            (0.72, False),
    "任職":            (0.72, False),
    "投资":            (0.60, False),

    # ── Weaker credit linkage (0.35 – 0.54) ────────────────────────
    "CUSTOMER":        (0.50, False),   # customer
    "SUPPLIER":        (0.50, False),   # supplier
    "BELONG":          (0.45, False),   # affiliation
    "MENTION":         (0.45, False),   # co-mentioned in document
    "REFLECTS":        (0.42, False),   # reflects / indicates
    "CAUSE":           (0.38, False),   # causal link
    "产生":            (0.35, False),
    "因果":            (0.38, False),
}

# ── Company-label filter constants ──────────────────────────────────────

_COMPANY_LABELS = frozenset({
    "COMPANY", "Subject", "PFCOMPANY", "PFUND", "SECURITY",
    "BANK", "INSURANCE", "TRUST", "FUND",
    "REGULATOR", "EXCHANGE", "PLATFORM", "AI_PROVIDER",
})

# ── Special threshold keywords ──────────────────────────────────────────

SPECIAL_THRESHOLD_KEYWORDS = (
    "银行",
    "支行",
    "中国人寿保险",
    "中国人民财产保险",
    "国家知识产权局",
    "中国证券",
    "中国电信",
    "中国太平洋",
)


@dataclass(frozen=True, slots=True)
class RelationEdge:
    source: str
    target: str
    relation_type: str   # Neo4j relationship type name, e.g. "INVEST"
    weight: float
    evidence_edge_ids: tuple[str, ...] = ()


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _normalized_company_name(value: str) -> str:
    """Normalize common Chinese legal-form differences for seed matching."""
    text = re.sub(r"[\s（）()·,，.。\-—_]", "", value or "")
    for token in ("股份有限公司", "有限责任公司", "有限公司", "股份", "有限", "责任", "公司"):
        text = text.replace(token, "")
    return text


def _is_company_node(node: dict) -> bool:
    """Return True if the node dict belongs to a company-like entity."""
    labels = node.get("labels", [])
    if not isinstance(labels, list):
        labels = [str(labels)]
    for label in labels:
        if label in _COMPANY_LABELS:
            return True
    entity_type = str(node.get("entity_type") or node.get("type") or "").upper()
    return entity_type in _COMPANY_LABELS


def _node_name(node: dict) -> str:
    """Extract the best display name from a serialised Neo4j node."""
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    return str(
        node.get("name")
        or node.get("title")
        or props.get("name")
        or props.get("COMPANY_NM")
        or props.get("PERSON_NM")
        or props.get("SECURITY_NM")
        or props.get("PFUND_NM")
        or node.get("id")
        or ""
    ).strip()


class RiskTransmissionService:
    """Cached relationship network and deterministic propagation calculator.

    Data is loaded lazily from Neo4j on first use and cached in memory.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded = False
        self._outgoing: dict[str, list[RelationEdge]] = {}
        self._entities: set[str] = set()
        self._resolve_cache: dict[str, tuple[str | None, str | None]] = {}

    @property
    def loaded(self) -> bool:
        return self._loaded

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return

            from core.database import Neo4jClient

            db = Neo4jClient.from_env()
            valid_types = sorted(NEO4J_RELATION_WEIGHTS.keys())
            label_conditions = " OR ".join(
                f"c1:{lbl}" for lbl in sorted(_COMPANY_LABELS)
            )
            label_conditions_c2 = " OR ".join(
                f"c2:{lbl}" for lbl in sorted(_COMPANY_LABELS)
            )

            # Find pairs of companies connected through a shared intermediate
            # node (person, event, or another company) within 1 hop each.
            # id(c1) < id(c2) deduplicates symmetric pairs.
            cypher = f"""
            MATCH (c1)-[r]-(shared)-[s]-(c2)
            WHERE ({label_conditions})
              AND ({label_conditions_c2})
              AND elementId(c1) < elementId(c2)
              AND type(r) IN $rel_types
              AND type(s) IN $rel_types
            WITH c1, c2, r, s
            RETURN coalesce(c1.COMPANY_NM, c1.name, c1.title, elementId(c1)) AS source_name,
                   coalesce(c2.COMPANY_NM, c2.name, c2.title, elementId(c2)) AS target_name,
                   type(r) AS rel1,
                   type(s) AS rel2
            LIMIT 200000
            """

            logger.info("[RiskTransmission] loading company links from Neo4j ...")
            try:
                rows, summary = db.execute_read_with_summary(
                    cypher, {"rel_types": valid_types}, timeout_seconds=120.0,
                )
            except Exception as exc:
                logger.exception("[RiskTransmission] Neo4j query failed: %s", exc)
                raise RuntimeError(
                    "无法从 Neo4j 图谱加载企业关联关系数据，"
                    "请确认图谱中存在 COMPANY/Subject 类节点及其关联关系。"
                ) from exc

            outgoing: dict[str, list[RelationEdge]] = defaultdict(list)
            entities: set[str] = set()
            edge_count = 0

            for row in rows:
                src = str(row.get("source_name") or "").strip()
                tgt = str(row.get("target_name") or "").strip()
                r1 = str(row.get("rel1") or "").strip()
                r2 = str(row.get("rel2") or "").strip()
                if not src or not tgt:
                    continue

                # Use the higher-weight relation as the combined edge weight
                w1, rev1 = NEO4J_RELATION_WEIGHTS.get(r1, (0.35, False))
                w2, rev2 = NEO4J_RELATION_WEIGHTS.get(r2, (0.35, False))
                combined_weight = max(w1, w2)
                combined_type = r1 if w1 >= w2 else r2

                if rev1 or rev2:
                    src, tgt = tgt, src

                outgoing[src].append(
                    RelationEdge(src, tgt, combined_type, combined_weight)
                )
                entities.add(src)
                entities.add(tgt)
                edge_count += 1

            self._outgoing = dict(outgoing)
            self._entities = entities
            self._loaded = True
            logger.info(
                "[RiskTransmission] loaded from Neo4j  entities=%d  edges=%d",
                len(entities),
                edge_count,
            )

    def _resolve_seed(self, raw_name: str) -> tuple[str | None, str | None]:
        name = raw_name.strip()
        if name in self._resolve_cache:
            return self._resolve_cache[name]
        if name in self._entities:
            # Some datasets contain both an old legal name and a current legal
            # name.  An exact alias can be a target-only node with no outgoing
            # transmission edges, while its legal-form variant owns the real
            # relationship records. Prefer the propagating variant.
            if self._outgoing.get(name):
                result = (name, None)
            else:
                normalized_name = _normalized_company_name(name)
                propagating_variants = [
                    entity
                    for entity in self._entities
                    if _normalized_company_name(entity) == normalized_name
                    and self._outgoing.get(entity)
                ]
                if propagating_variants:
                    result = (
                        max(
                            propagating_variants,
                            key=lambda item: (
                                len(self._outgoing.get(item, ())),
                                -len(item),
                            ),
                        ),
                        None,
                    )
                else:
                    result = (name, None)
        else:
            matches = sorted(
                entity for entity in self._entities if name and name in entity
            )
            if len(matches) == 1:
                result = (matches[0], None)
            elif len(matches) > 1:
                result = (
                    None,
                    f"起始企业“{name}”匹配到多个企业，请先确认完整名称："
                    f"{', '.join(matches[:8])}",
                )
            else:
                normalized_name = _normalized_company_name(name)
                normalized_matches = sorted(
                    entity
                    for entity in self._entities
                    if normalized_name
                    and _normalized_company_name(entity) == normalized_name
                )
                if normalized_matches:
                    result = (
                        max(
                            normalized_matches,
                            key=lambda item: (
                                len(self._outgoing.get(item, ())),
                                -len(item),
                            ),
                        ),
                        None,
                    )
                else:
                    result = (
                        None,
                        f"关系数据中未找到起始企业“{name}”",
                    )
        self._resolve_cache[name] = result
        return result

    @staticmethod
    def _threshold(name: str, default: float) -> float:
        return (
            0.98
            if any(keyword in name for keyword in SPECIAL_THRESHOLD_KEYWORDS)
            else default
        )

    def analyze(
        self,
        initial_entity_names: list[str],
        *,
        max_depth: int = 4,
        max_rounds: int = 8,
        threshold: float = 0.795,
        max_nodes: int = 5000,
        max_paths: int = 100,
        known_node_ids: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run risk transmission on the full Neo4j-loaded enterprise graph."""
        self._ensure_loaded()
        return self._run_transmission(
            outgoing=self._outgoing,
            entities=self._entities,
            resolve_cache=self._resolve_cache,
            initial_entity_names=initial_entity_names,
            max_depth=max_depth,
            max_rounds=max_rounds,
            threshold=threshold,
            max_nodes=max_nodes,
            max_paths=max_paths,
            known_node_ids=known_node_ids,
            data_source="neo4j_graph",
        )

    def analyze_on_subgraph(
        self,
        subgraph_nodes: list[dict[str, Any]],
        subgraph_edges: list[dict[str, Any]],
        initial_entity_names: list[str],
        *,
        max_depth: int = 4,
        max_rounds: int = 8,
        threshold: float = 0.795,
        max_nodes: int = 5000,
        max_paths: int = 100,
        known_node_ids: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run risk transmission constrained to the evidence subgraph.

        Instead of loading the full Neo4j enterprise graph, this method builds
        the company-company adjacency list exclusively from the nodes and edges
        already retrieved by ``expand_subgraph()``.  This guarantees that every
        risk-path entity is visible in the graph view.
        """
        outgoing, entities, resolve_cache, node_id_map = (
            self._build_graph_from_subgraph(subgraph_nodes, subgraph_edges)
        )
        if known_node_ids is None:
            known_node_ids = {}
        # Merge subgraph node IDs without overwriting explicit mappings
        merged_ids = {**node_id_map, **known_node_ids}
        logger.info(
            "[RiskTransmission] subgraph mode: companies=%d edges=%d seeds=%d",
            len(entities), sum(len(v) for v in outgoing.values()),
            len(initial_entity_names),
        )
        return self._run_transmission(
            outgoing=outgoing,
            entities=entities,
            resolve_cache=resolve_cache,
            initial_entity_names=initial_entity_names,
            max_depth=max_depth,
            max_rounds=max_rounds,
            threshold=threshold,
            max_nodes=max_nodes,
            max_paths=max_paths,
            known_node_ids=merged_ids,
            data_source="evidence_subgraph",
        )

    # ── internal helpers ────────────────────────────────────────────────

    @staticmethod
    def _build_graph_from_subgraph(
        subgraph_nodes: list[dict[str, Any]],
        subgraph_edges: list[dict[str, Any]],
    ) -> tuple[
        dict[str, list["RelationEdge"]],
        set[str],
        dict[str, tuple[str | None, str | None]],
        dict[str, str],
    ]:
        """Construct a company→company adjacency graph from subgraph data.

        Returns (outgoing, entities, resolve_cache, node_id_map).
        """
        # Step 1: Index company nodes by name and build name↔id maps
        company_names: set[str] = set()
        name_to_id: dict[str, str] = {}
        id_to_name: dict[str, str] = {}

        for node in subgraph_nodes:
            if not _is_company_node(node):
                continue
            name = _node_name(node)
            if not name:
                continue
            company_names.add(name)
            node_id = str(
                node.get("id")
                or node.get("element_id")
                or _stable_id("rt-node", name)
            ).strip()
            if node_id:
                name_to_id[name] = node_id
                id_to_name[node_id] = name

        # Step 2: Preserve direct company-to-company risk relations and build
        # additional company pairs connected through a shared evidence node.
        outgoing: dict[str, list[RelationEdge]] = defaultdict(list)

        # node_id → [(neighbor_id, relation, weight, source_edge_id)]
        adj: dict[str, list[tuple[str, str, float, str]]] = defaultdict(list)
        for edge in subgraph_edges:
            src = str(edge.get("source") or edge.get("start") or "").strip()
            tgt = str(edge.get("target") or edge.get("end") or "").strip()
            rel = str(edge.get("relation") or edge.get("label") or edge.get("type") or "").strip()
            if not src or not tgt:
                continue
            weight_info = NEO4J_RELATION_WEIGHTS.get(rel)
            if weight_info is None:
                continue
            w, reverse = weight_info
            evidence_id = str(
                edge.get("id")
                or _stable_id("evidence-edge", f"{src}|{rel}|{tgt}")
            )
            adj[src].append((tgt, rel, w, evidence_id))
            adj[tgt].append((src, rel, w, evidence_id))

            src_name = id_to_name.get(src)
            tgt_name = id_to_name.get(tgt)
            if src_name and tgt_name:
                direct_source, direct_target = (
                    (tgt_name, src_name) if reverse else (src_name, tgt_name)
                )
                outgoing[direct_source].append(RelationEdge(
                    direct_source,
                    direct_target,
                    rel,
                    w,
                    (evidence_id,),
                ))
                # 双向建边：KG 中关系方向不可靠（起始主体常只有“被指向”的边），
                # 单向建图会导致主体无出边 → 传导恒为 0 路径。
                outgoing[direct_target].append(RelationEdge(
                    direct_target,
                    direct_source,
                    rel,
                    w,
                    (evidence_id,),
                ))

        # Find pairs of companies connected via a shared intermediate node
        # (the same pattern as the original Neo4j 2-hop query).
        seen_pairs: set[tuple[str, str]] = set()
        for intermediate_id, neighbors in adj.items():
            # Only consider non-company intermediates
            intermediate_name = id_to_name.get(intermediate_id, "")
            if intermediate_name in company_names:
                continue

            companies = [
                (nid, rel, w, evidence_id)
                for nid, rel, w, evidence_id in neighbors
                if id_to_name.get(nid, "") in company_names
            ]
            for i in range(len(companies)):
                for j in range(i + 1, len(companies)):
                    c1_id, r1, w1, evidence_id1 = companies[i]
                    c2_id, r2, w2, evidence_id2 = companies[j]
                    c1_name = id_to_name.get(c1_id, c1_id)
                    c2_name = id_to_name.get(c2_id, c2_id)
                    if not c1_name or not c2_name:
                        continue
                    pair_key = (
                        (c1_name, c2_name)
                        if c1_name < c2_name
                        else (c2_name, c1_name)
                    )
                    if pair_key in seen_pairs:
                        continue
                    seen_pairs.add(pair_key)

                    combined_weight = max(w1, w2)
                    combined_type = r1 if w1 >= w2 else r2
                    outgoing[c1_name].append(
                        RelationEdge(
                            c1_name,
                            c2_name,
                            combined_type,
                            combined_weight,
                            (evidence_id1, evidence_id2),
                        )
                    )
                    # 共享中间节点的关联视为无向：双向建边，两侧均可向外传导
                    outgoing[c2_name].append(
                        RelationEdge(
                            c2_name,
                            c1_name,
                            combined_type,
                            combined_weight,
                            (evidence_id1, evidence_id2),
                        )
                    )

        # Step 3: Build resolve cache — every company name resolves to itself
        resolve_cache: dict[str, tuple[str | None, str | None]] = {
            name: (name, None) for name in company_names
        }

        return dict(outgoing), company_names, resolve_cache, name_to_id

    def _run_transmission(
        self,
        outgoing: dict[str, list["RelationEdge"]],
        entities: set[str],
        resolve_cache: dict[str, tuple[str | None, str | None]],
        initial_entity_names: list[str],
        *,
        max_depth: int,
        max_rounds: int,
        threshold: float,
        max_nodes: int,
        max_paths: int,
        known_node_ids: dict[str, str] | None,
        data_source: str,
    ) -> dict[str, Any]:
        """Core DyCreditTransmission algorithm, shared by ``analyze()`` and
        ``analyze_on_subgraph()``.

        All graph data is received via parameters so the algorithm is
        data-source agnostic.
        """
        # Resolve seed names using the provided outgoing graph and cache
        warnings: list[str] = []
        seeds: list[str] = []
        _resolve_cache = resolve_cache  # mutate for this run

        def _resolve_one(raw_name: str) -> tuple[str | None, str | None]:
            name = raw_name.strip()
            if name in _resolve_cache:
                return _resolve_cache[name]
            if name in entities:
                if outgoing.get(name):
                    result = (name, None)
                else:
                    normalized = _normalized_company_name(name)
                    propagating = [
                        e for e in entities
                        if _normalized_company_name(e) == normalized
                        and outgoing.get(e)
                    ]
                    result = (
                        (max(propagating, key=lambda item: (len(outgoing.get(item, ())), -len(item))), None)
                        if propagating
                        else (name, None)
                    )
            else:
                matches = sorted(e for e in entities if name and name in e)
                if len(matches) == 1:
                    result = (matches[0], None)
                elif len(matches) > 1:
                    result = (
                        None,
                        f"起始企业“{name}”匹配到多个企业，请先确认完整名称："
                        f"{', '.join(matches[:8])}",
                    )
                else:
                    normalized = _normalized_company_name(name)
                    norm_matches = sorted(
                        e for e in entities
                        if normalized and _normalized_company_name(e) == normalized
                    )
                    result = (
                        (max(norm_matches, key=lambda item: (len(outgoing.get(item, ())), -len(item))), None)
                        if norm_matches
                        else (None, f"关系数据中未找到起始企业“{name}”")
                    )
            _resolve_cache[name] = result
            return result

        for raw_name in initial_entity_names:
            resolved, warning = _resolve_one(raw_name)
            if not resolved and known_node_ids and raw_name in known_node_ids:
                resolved = raw_name
                warning = (
                    f"起始企业“{raw_name}”已在知识图谱中确认，"
                    "但企业关系传播图中暂无关联边"
                )
            if warning:
                warnings.append(warning)
            if resolved and resolved not in seeds:
                seeds.append(resolved)
        if not seeds:
            raise ValueError("没有找到有效的起始风险企业")

        depth_limit = max(1, min(int(max_depth or 4), 8))
        round_limit = max(1, min(int(max_rounds or 8), 20))
        node_limit = max(100, min(int(max_nodes or 5000), 20000))
        current_seeds = list(seeds)
        blocked: set[str] = set()
        activated: set[str] = set(seeds)
        best_chain: dict[str, list[RelationEdge]] = {seed: [] for seed in seeds}
        result_rows: list[dict[str, Any]] = []
        rounds: list[dict[str, Any]] = []
        truncated = False

        for round_number in range(1, round_limit + 1):
            if not current_seeds:
                break
            current_set = set(current_seeds)
            levels = {seed: 0 for seed in current_seeds}
            queue: deque[str] = deque(current_seeds)
            discovered = list(current_seeds)

            while queue and len(discovered) < node_limit:
                source = queue.popleft()
                source_level = levels[source]
                if source_level >= depth_limit:
                    continue
                for edge in outgoing.get(source, ()):
                    target = edge.target
                    if target in blocked or target in levels:
                        continue
                    levels[target] = source_level + 1
                    discovered.append(target)
                    queue.append(target)
                    if len(discovered) >= node_limit:
                        truncated = True
                        break

            influence = {seed: 1.0 for seed in current_seeds}
            incoming: dict[str, list[RelationEdge]] = defaultdict(list)
            for source in discovered:
                source_level = levels[source]
                if source in blocked and source not in current_set:
                    continue
                for edge in outgoing.get(source, ()):
                    target_level = levels.get(edge.target)
                    # 允许同层边（含种子与种子之间的直连）；仅排除回向边。
                    # 否则多主体同时作为种子时，种子间的关联无法形成传导路径。
                    if target_level is not None and source_level <= target_level:
                        incoming[edge.target].append(edge)

            next_seeds: list[str] = []
            round_rows: list[dict[str, Any]] = []
            for target in sorted(discovered, key=lambda item: (levels[item], item)):
                valid: list[tuple[RelationEdge, float]] = []
                remaining = 1.0
                for edge in incoming.get(target, ()):
                    predecessor_value = influence.get(edge.source, 0.0)
                    contribution = min(predecessor_value, 1.0) * edge.weight
                    if contribution <= 0.000001:
                        continue
                    valid.append((edge, contribution))
                    remaining *= 1.0 - contribution
                if not valid:
                    continue
                risk_value = max(0.0, min(1.0, 1.0 - remaining))
                strongest_edge, _ = max(valid, key=lambda item: item[1])
                if target in current_set:
                    # 目标本身也是种子（风险源头）：不参与激活推进（影响值保持 1.0），
                    # 但仍生成一条种子间传导路径行，保证多主体种子间的关联可见。
                    result_rows.append({
                        "target": target,
                        "influence": risk_value,
                        "round": round_number,
                        "chain": [
                            *best_chain.get(strongest_edge.source, []),
                            strongest_edge,
                        ],
                        "activated": True,
                    })
                    continue
                influence[target] = risk_value
                best_chain[target] = [
                    *best_chain.get(strongest_edge.source, []),
                    strongest_edge,
                ]
                for edge, _ in valid:
                    round_rows.append({
                        "qqqymc": edge.source,
                        "dqqymc": target,
                        "relation": edge.relation_type,
                        "weight": edge.weight,
                        "yxlsz": round(risk_value, 5),
                    })
                if (
                    risk_value > self._threshold(target, threshold) + 1e-9
                    and target not in activated
                ):
                    next_seeds.append(target)
                    activated.add(target)

                result_rows.append({
                    "target": target,
                    "influence": risk_value,
                    "round": round_number,
                    "chain": best_chain[target],
                    "activated": target in next_seeds,
                })

            rounds.append({
                "round": round_number,
                "seedEntities": current_seeds,
                "newRiskEntities": next_seeds,
                "triples": round_rows,
            })
            blocked.update(current_seeds)
            current_seeds = next_seeds

        known_ids = known_node_ids or {}
        ranked = sorted(
            result_rows,
            key=lambda row: (row["activated"], row["influence"], -row["round"]),
            reverse=True,
        )
        paths: list[dict[str, Any]] = []
        transmission_nodes: dict[str, dict[str, Any]] = {}
        transmission_edges: dict[str, dict[str, Any]] = {}
        for row in ranked[: max(1, min(int(max_paths or 100), 500))]:
            chain: list[RelationEdge] = row["chain"]
            if not chain:
                continue
            names = [chain[0].source, *[edge.target for edge in chain]]
            node_ids = [
                known_ids.get(name) or _stable_id("rt-node", name) for name in names
            ]
            edge_ids: list[str] = []
            relations: list[str] = []
            steps: list[dict[str, Any]] = []
            for index, edge in enumerate(chain):
                edge_id = _stable_id(
                    "rt-edge",
                    f"{edge.source}|{edge.relation_type}|{edge.target}",
                )
                edge_ids.append(edge_id)
                relations.append(edge.relation_type)
                steps.append({
                    "from": edge.source,
                    "relation": edge.relation_type,
                    "to": edge.target,
                    "weight": edge.weight,
                    "source_evidence": list(edge.evidence_edge_ids),
                })
                transmission_edges[edge_id] = {
                    "id": edge_id,
                    "source": node_ids[index],
                    "target": node_ids[index + 1],
                    "relation": edge.relation_type,
                    "confidence": edge.weight,
                }
            for name, node_id in zip(names, node_ids):
                transmission_nodes[node_id] = {
                    "id": node_id,
                    "type": "COMPANY",
                    "label": name,
                    "name": name,
                    "title": name,
                    "score": round(row["influence"], 5),
                    "risk_level": (
                        "high" if row["influence"] > threshold
                        else "medium" if row["influence"] >= 0.6
                        else "low"
                    ),
                    "properties": {
                        "name": name,
                        "source": "risk_transmission_algorithm",
                    },
                }
            risk_level = (
                "high" if row["influence"] > threshold
                else "medium" if row["influence"] >= 0.6
                else "low"
            )
            path_id = _stable_id("rt-path", f"{row['round']}|{'|'.join(names)}")
            paths.append({
                "path_id": path_id,
                "node_ids": node_ids,
                "edge_ids": edge_ids,
                "path_text": " → ".join(names),
                "path_description": (
                    f"第{row['round']}轮风险传播，综合影响值"
                    f"{row['influence']:.3f}：{' → '.join(names)}"
                ),
                "description": (
                    f"{' → '.join(names)}，综合影响值 {row['influence']:.3f}"
                ),
                "risk_level": risk_level,
                "score": round(row["influence"] * 100, 2),
                "confidence": round(row["influence"], 5),
                "path_type": "credit_risk_transmission",
                "affected_entities": names,
                "relations": relations,
                "steps": steps,
                "source_evidence": list(dict.fromkeys(
                    evidence_id
                    for edge in chain
                    for evidence_id in edge.evidence_edge_ids
                )),
                "transmission_round": row["round"],
                "activated": row["activated"],
                "algorithm": "DyCreditTransmission",
            })

        return {
            "algorithm": "DyCreditTransmission",
            "dataSource": data_source,
            "seedEntities": seeds,
            "paths": paths,
            "rounds": rounds,
            "nodes": list(transmission_nodes.values()),
            "edges": list(transmission_edges.values()),
            "warnings": warnings,
            "summary": {
                "roundCount": len(rounds),
                "pathCount": len(paths),
                "activatedEntityCount": max(0, len(activated) - len(seeds)),
                "truncated": truncated,
            },
        }


_service: RiskTransmissionService | None = None
_service_lock = threading.Lock()


def get_risk_transmission_service() -> RiskTransmissionService:
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = RiskTransmissionService()
    return _service
