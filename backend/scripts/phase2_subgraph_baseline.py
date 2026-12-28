"""Phase 2 基线：expand_subgraph 冷查询计时（evidence_first / safe_default）。"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.database import Neo4jClient  # noqa: E402
from api.graph_routes import LAYER_LABEL_MAP, expand_subgraph  # noqa: E402


def main() -> None:
    client = Neo4jClient.from_env()
    rows = client.execute_read(
        "MATCH (n:COMPANY) WHERE n.COMPANY_NM CONTAINS '徐工' "
        "RETURN elementId(n) AS eid, n.COMPANY_NM AS nm LIMIT 3",
        timeout_seconds=30,
    )
    print("seed candidates:", rows)
    if not rows:
        return
    for policy in ("evidence_first", "safe_default"):
        t0 = time.perf_counter()
        result = expand_subgraph(
            db=client,
            center_ids=[rows[0]["eid"]],
            depth=2,
            node_limit=1000,
            edge_limit=4000,
            relation_whitelist=None,
            layer_whitelist=list(LAYER_LABEL_MAP.keys()),
            expansion_policy=policy,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        print(
            f"[baseline] policy={policy} elapsed={elapsed_ms}ms "
            f"nodes={len(result.get('nodes', []))} edges={len(result.get('edges', []))}"
        )


if __name__ == "__main__":
    main()
