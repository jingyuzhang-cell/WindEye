"""Neo4j Index Manager — creates and manages full-text, B-tree, and vector indexes."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


# ── All business labels used in the knowledge graph ──────────────────────
# Must match LAYER_LABEL_MAP in api/graph_routes.py

_ALL_SUBJECT_LABELS = [
    "Subject", "COMPANY", "PERSON", "PFCOMPANY", "PFUND", "SECURITY",
    "BANK", "REGULATOR", "EXCHANGE", "LEGAL_REP", "DIRECTOR",
    "SUPERVISOR", "EXECUTIVE", "PLATFORM", "AI_PROVIDER",
    "Actor", "Account",
]
_ALL_EVENT_LABELS = [
    "Event", "EVENT", "SubEvent", "SUB_EVENT", "TIME", "Means",
]
_ALL_FEATURE_LABELS = [
    "Feature", "RiskFeature", "RiskFactor",
    "AdvantageHolder", "Influence", "DisadvantageHolder", "Advantage",
]
_ALL_REGULATION_LABELS = [
    "Regulation", "Law", "Action", "PartyWithResponsibility",
    "Chapter", "Section", "Responsibility", "RegulatoryAuthority",
    "Restriction", "PunishmentMeasure", "Punishment", "Violation", "Title",
]

_ALL_KG_LABELS = (
    _ALL_SUBJECT_LABELS + _ALL_EVENT_LABELS + _ALL_FEATURE_LABELS + _ALL_REGULATION_LABELS
)

# ── Search properties ────────────────────────────────────────────────────

_NAME_PROPERTIES = [
    "name", "title", "COMPANY_NM", "PERSON_NM", "zh_name",
    "event_name", "regulation_name", "law_name", "factor_nm", "feature_nm",
]
_CONTENT_PROPERTIES = [
    "e_text", "definition", "description", "content", "text", "summary",
]

# ── Recommended index / constraint definitions ───────────────────────────
# Each entry is a Cypher statement (idempotent — uses IF NOT EXISTS).

_RECOMMENDED_INDEXES: list[str] = [
    # -- B-tree property indexes for MERGE / exact lookup --------------------
    "CREATE INDEX person_id_idx IF NOT EXISTS FOR (n:PERSON) ON (n.ID);",
    "CREATE INDEX company_orgnum_idx IF NOT EXISTS FOR (n:COMPANY) ON (n.ORGNUM);",
    "CREATE INDEX person_crawl_batch_idx IF NOT EXISTS FOR (n:PERSON) ON (n.crawl_batch);",
    "CREATE INDEX company_nm_idx IF NOT EXISTS FOR (n:COMPANY) ON (n.COMPANY_NM);",
    "CREATE INDEX person_nm_idx IF NOT EXISTS FOR (n:PERSON) ON (n.PERSON_NM);",

    # -- Additional B-tree indexes for common exact lookups -----------------
    "CREATE INDEX company_name_idx IF NOT EXISTS FOR (n:COMPANY) ON (n.name);",
    "CREATE INDEX person_name_idx IF NOT EXISTS FOR (n:PERSON) ON (n.name);",
    "CREATE INDEX event_name_idx IF NOT EXISTS FOR (n:EVENT) ON (n.name);",
    "CREATE INDEX feature_name_idx IF NOT EXISTS FOR (n:RiskFeature) ON (n.name);",
    "CREATE INDEX regulation_name_idx IF NOT EXISTS FOR (n:Law) ON (n.name);",
    "CREATE INDEX regulation_title_idx IF NOT EXISTS FOR (n:Law) ON (n.title);",
    "CREATE INDEX event_title_idx IF NOT EXISTS FOR (n:EVENT) ON (n.title);",
    "CREATE INDEX person_title_idx IF NOT EXISTS FOR (n:PERSON) ON (n.title);",

    # -- Relationship property indexes ---------------------------------------
    "CREATE INDEX executive_position_idx IF NOT EXISTS FOR ()-[r:EXECUTIVE]-() ON (r.position);",

    # -- Unique constraints (also act as indexes) ----------------------------
    "CREATE CONSTRAINT company_name_unique IF NOT EXISTS FOR (n:COMPANY) REQUIRE n.name IS UNIQUE;",
]

# ── Full-text indexes (separate: Neo4j doesn't support IF NOT EXISTS well) ─

def _build_fulltext_name_index_stmt() -> str:
    """Build the fulltext index statement for name properties across ALL labels.

    Uses 'simple' analyzer — treats the entire keyword as one token,
    which is correct for Chinese entity names (公司名、人名 etc.).
    """
    labels = "|".join(_ALL_KG_LABELS)
    props = ", ".join(f"n.{p}" for p in _NAME_PROPERTIES)
    return (
        f"CREATE FULLTEXT INDEX entity_name_ft_idx IF NOT EXISTS "
        f"FOR (n:{labels}) ON EACH [{props}] "
        f"OPTIONS {{indexConfig: {{`fulltext.analyzer`: 'simple'}}}};"
    )


def _build_fulltext_content_index_stmt() -> str:
    """Build the fulltext index statement for content properties.

    Uses 'simple' analyzer — content fields (e_text, description, etc.)
    are searched as whole phrases, which matches the CONTAINS semantics.
    """
    # Content properties mostly live on Event/Feature/Regulation nodes
    labels = "|".join(_ALL_EVENT_LABELS + _ALL_FEATURE_LABELS + _ALL_REGULATION_LABELS)
    props = ", ".join(f"n.{p}" for p in _CONTENT_PROPERTIES)
    return (
        f"CREATE FULLTEXT INDEX entity_content_ft_idx IF NOT EXISTS "
        f"FOR (n:{labels}) ON EACH [{props}] "
        f"OPTIONS {{indexConfig: {{`fulltext.analyzer`: 'simple'}}}};"
    )


# Legacy index kept for backward compatibility (will be dropped after migration)
_LEGACY_FT_INDEX_STMT = (
    "CREATE FULLTEXT INDEX entity_ft_idx IF NOT EXISTS "
    "FOR (n:COMPANY|PERSON|EVENT|RiskFeature|Law|Regulation) "
    "ON EACH [n.name, n.COMPANY_NM, n.PERSON_NM, n.title];"
)

# Subset used by the executive crawler (fast path — no full-text overhead).
_CRAWLER_INDEXES: list[str] = [
    "CREATE INDEX person_id_idx IF NOT EXISTS FOR (n:PERSON) ON (n.ID);",
    "CREATE INDEX company_orgnum_idx IF NOT EXISTS FOR (n:COMPANY) ON (n.ORGNUM);",
    "CREATE INDEX person_crawl_batch_idx IF NOT EXISTS FOR (n:PERSON) ON (n.crawl_batch);",
    "CREATE INDEX company_nm_idx IF NOT EXISTS FOR (n:COMPANY) ON (n.COMPANY_NM);",
    "CREATE INDEX person_nm_idx IF NOT EXISTS FOR (n:PERSON) ON (n.PERSON_NM);",
    "CREATE INDEX executive_position_idx IF NOT EXISTS FOR ()-[r:EXECUTIVE]-() ON (r.position);",
    "CREATE CONSTRAINT company_name_unique IF NOT EXISTS FOR (n:COMPANY) REQUIRE n.name IS UNIQUE;",
]

_FULLTEXT_INDEXES: list[str] = [
    _build_fulltext_name_index_stmt(),
    _build_fulltext_content_index_stmt(),
]


class IndexManager:
    """Manages Neo4j database indexes for optimal query performance.

    Index types:
    - Full-text: For keyword search on entity names/descriptions
    - B-tree: For exact property lookups and sorting
    - Vector: For semantic similarity search on embeddings

    Usage::

        from core.database import Neo4jClient
        client = Neo4jClient.from_env()
        mgr = IndexManager(client)
        mgr.ensure_indexes()          # all recommended indexes
        mgr.ensure_crawler_indexes()  # subset needed by executive crawler
    """

    def __init__(self, db_client: Any = None) -> None:
        """*db_client* must have an ``execute_read(query, **params)`` method
        that accepts a Cypher string and returns a result (or None).
        """
        self._db = db_client

    # ------------------------------------------------------------------

    def ensure_indexes(self) -> dict[str, int]:
        """Create **all** recommended indexes and constraints.

        Returns a dict with ``created`` / ``skipped`` / ``errors`` counts.
        """
        counts = self._execute_index_list(_RECOMMENDED_INDEXES, label="btree")
        ft_counts = self._execute_index_list(_FULLTEXT_INDEXES, label="fulltext")
        for k in ("created", "skipped", "errors"):
            counts[k] += ft_counts.get(k, 0)
        return counts

    def ensure_crawler_indexes(self) -> dict[str, int]:
        """Create only the indexes needed by the executive crawler.

        This is a fast subset of ``ensure_indexes()`` that skips
        full-text and vector indexes.
        """
        return self._execute_index_list(_CRAWLER_INDEXES, label="crawler")

    def ensure_fulltext_indexes(self) -> dict[str, int]:
        """Create the full-text indexes only (name + content)."""
        return self._execute_index_list(_FULLTEXT_INDEXES, label="fulltext")

    # ------------------------------------------------------------------

    def _execute_index_list(
        self, statements: list[str], label: str = ""
    ) -> dict[str, int]:
        counts = {"created": 0, "skipped": 0, "errors": 0}

        if self._db is None:
            logger.warning(
                "IndexManager: no db client — cannot execute %s indexes", label
            )
            return counts

        for stmt in statements:
            try:
                self._db.execute_read(stmt, timeout_seconds=30.0)
                counts["created"] += 1
                # Extract a short description for the log line
                desc = stmt.split("IF NOT EXISTS")[0].strip().rstrip(";")
                logger.info("IndexManager [%s]: %s", label, desc[:120])
            except Exception as exc:
                err_msg = str(exc).lower()
                # Neo4j "already exists" or "equivalent index" → not an error
                if any(kw in err_msg for kw in (
                    "already exists", "equivalent", "duplicate",
                    "index already", "constraint already",
                )):
                    counts["skipped"] += 1
                    logger.debug("IndexManager [%s]: skipped (exists)", label)
                else:
                    counts["errors"] += 1
                    logger.warning(
                        "IndexManager [%s]: error — %s", label, exc
                    )

        logger.info(
            "IndexManager [%s]: done — created=%d, skipped=%d, errors=%d",
            label, counts["created"], counts["skipped"], counts["errors"],
        )
        return counts

    # ------------------------------------------------------------------

    @staticmethod
    def fulltext_index_names() -> dict[str, str]:
        """Return the fulltext index names used by the query layer."""
        return {
            "name": "entity_name_ft_idx",
            "content": "entity_content_ft_idx",
        }
