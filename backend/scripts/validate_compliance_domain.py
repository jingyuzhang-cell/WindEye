"""合规领域数据库基线验收（Phase 1 冻结前）。

对 indicator_dimension / indicator_definition 的种子数据做自动断言：
  1. 表/列/索引/唯一约束存在；
  2. 34 条 active v1 指标，indicator_code 无重复、code+version 唯一；
  3. 一级维度齐全，权重 0.35/0.35/0.30 且和 = 1.0；
  4. 同一一级下三级权重之和 = 1.0（防 1/n 量化漂移）；
  5. 字段语义（l1/l2/l3/category/weight/base_score/version/status/sort_order）
     与 34 指标引擎 INDICATOR_DEFINITIONS 完全一致。

运行：backend/venv/Scripts/python.exe scripts/validate_compliance_domain.py
退出码：0 = 全部通过；1 = 存在失败项。
"""

from __future__ import annotations

import asyncio
import io
import sys
from decimal import Decimal
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from dra_ma.tools.compliance_indicator_engine import INDICATOR_DEFINITIONS  # noqa: E402

ENV_FILE = BACKEND_DIR / ".env"

# 期望：一级维度编码 / 名称 / 权重
EXPECTED_L1 = [
    ("L1_DATA", "数据合规性", Decimal("0.35")),
    ("L1_ALGO", "算法合规性", Decimal("0.35")),
    ("L1_CONTENT", "内容合规性", Decimal("0.30")),
]

EXPECTED_TABLES = [
    "indicator_dimension",
    "indicator_definition",
    "compliance_evaluation",
    "indicator_result",
    "rule_match",
    "law_match",
    "evidence_reference",
]

EXPECTED_GA_COLUMNS = [
    "task_id",
    "subgraph_ref",
    "subgraph_hash",
    "evidence_package",
    "community_result",
    "transmission_result",
]

# 冻结 v1：评价记录必须可追溯到指标定义版本 / 规则版本 / 引擎版本
EXPECTED_CEV_COLUMNS = [
    "engine_version",
    "indicator_definition_version",
    "rule_version",
]


def load_cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


class Checker:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))

    def summary(self) -> int:
        failed = [r for r in self.results if not r[1]]
        print("\n" + "=" * 70)
        for name, ok, detail in self.results:
            mark = "PASS" if ok else "FAIL"
            print(f"  [{mark}] {name}" + (f"  → {detail}" if detail else ""))
        print("=" * 70)
        print(f"结果：{len(self.results) - len(failed)} 通过 / {len(failed)} 失败")
        return 1 if failed else 0


async def main() -> int:
    cfg = load_cfg()
    url = (
        f"mysql+asyncmy://{cfg['MYSQL_USER']}:{cfg['MYSQL_PASSWORD']}"
        f"@{cfg['MYSQL_HOST']}:{cfg['MYSQL_PORT']}/{cfg['MYSQL_DATABASE']}?charset=utf8mb4"
    )
    engine = create_async_engine(url, echo=False)
    ck = Checker()

    async with engine.begin() as conn:
        async def scalar(sql: str):
            return (await conn.execute(text(sql))).scalar()

        async def fetchall(sql: str):
            return (await conn.execute(text(sql))).all()

        # ── 1. 表存在 ────────────────────────────────────────────────
        existing_tables = {
            r[0]
            for r in await fetchall(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE()"
            )
        }
        for t in EXPECTED_TABLES:
            ck.check(f"表存在 {t}", t in existing_tables)

        # ── 2. governance_analysis 增列 + 索引 ────────────────────────
        ga_cols = {
            r[0]
            for r in await fetchall(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'governance_analysis'"
            )
        }
        for col in EXPECTED_GA_COLUMNS:
            ck.check(f"governance_analysis.{col} 存在", col in ga_cols)

        cev_cols = {
            r[0]
            for r in await fetchall(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'compliance_evaluation'"
            )
        }
        for col in EXPECTED_CEV_COLUMNS:
            ck.check(f"compliance_evaluation.{col} 存在", col in cev_cols)

        ga_idx = {
            r[0]
            for r in await fetchall(
                "SELECT INDEX_NAME FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'governance_analysis'"
            )
        }
        ck.check("索引 idx_ga_task_id 存在", "idx_ga_task_id" in ga_idx)

        # ── 3. 唯一约束 ──────────────────────────────────────────────
        uniq_indef = await scalar(
            "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'indicator_definition' "
            "AND CONSTRAINT_TYPE = 'UNIQUE' AND CONSTRAINT_NAME = 'idx_indef_code_version'"
        )
        ck.check("indicator_definition (code,version) 唯一约束", uniq_indef == 1)

        # ── 4. 一级维度 ──────────────────────────────────────────────
        l1_rows = await fetchall(
            "SELECT code, name, weight FROM indicator_dimension WHERE level='l1' ORDER BY sort_order"
        )
        l1_map = {r[0]: (r[1], r[2]) for r in l1_rows}
        ck.check("一级维度数量 = 3", len(l1_rows) == 3, f"实际 {len(l1_rows)}")

        l1_weight_sum = sum((Decimal(str(r[2])) for r in l1_rows if r[2] is not None), Decimal(0))
        for code, name, weight in EXPECTED_L1:
            got = l1_map.get(code)
            ok = got is not None and got[0] == name and Decimal(str(got[1])) == weight
            ck.check(
                f"一级维度 {name} 权重 {weight}",
                ok,
                f"实际 {got}",
            )
        ck.check(
            "一级维度权重之和 = 1.00",
            l1_weight_sum == Decimal("1.00"),
            f"实际 {l1_weight_sum}",
        )

        # ── 5. 二级维度 ──────────────────────────────────────────────
        l2_rows = await fetchall(
            "SELECT code, name, parent_code FROM indicator_dimension WHERE level='l2' ORDER BY sort_order"
        )
        ck.check("二级维度数量 = 12", len(l2_rows) == 12, f"实际 {len(l2_rows)}")
        valid_parents = {r[0] for r in l1_rows}
        bad_parent = [r for r in l2_rows if r[2] not in valid_parents]
        ck.check("二级维度 parent_code 均指向一级", not bad_parent, f"异常 {bad_parent}")

        # ── 6. 指标定义条数 / 状态 / 版本 ────────────────────────────
        total = await scalar("SELECT COUNT(*) FROM indicator_definition")
        active_v1 = await scalar(
            "SELECT COUNT(*) FROM indicator_definition WHERE status='active' AND version=1"
        )
        ck.check("indicator_definition 总数 = 34", total == 34, f"实际 {total}")
        ck.check("active v1 指标 = 34", active_v1 == 34, f"实际 {active_v1}")

        distinct_codes = await scalar(
            "SELECT COUNT(DISTINCT code) FROM indicator_definition WHERE version=1"
        )
        ck.check("v1 indicator_code 无重复", distinct_codes == 34, f"distinct {distinct_codes}")

        dup_code_version = await scalar(
            "SELECT COUNT(*) FROM ("
            "  SELECT code, version, COUNT(*) c FROM indicator_definition "
            "  GROUP BY code, version HAVING c > 1"
            ") t"
        )
        ck.check("(code,version) 无重复组", dup_code_version == 0, f"重复组 {dup_code_version}")

        # ── 7. 三级权重之和 = 1.0（按一级分组）────────────────────────
        l1_of = {r[0]: r[1] for r in l1_rows}  # code -> name
        weight_rows = await fetchall(
            "SELECT l1_code, weight FROM indicator_definition WHERE status='active' AND version=1"
        )
        l1_weight_sum_l3: dict[str, Decimal] = {}
        for l1_code, w in weight_rows:
            l1_weight_sum_l3[l1_code] = l1_weight_sum_l3.get(l1_code, Decimal(0)) + Decimal(str(w))
        for l1_code, s in l1_weight_sum_l3.items():
            name = l1_of.get(l1_code, l1_code)
            ok = s == Decimal("1.000000")
            ck.check(
                f"三级权重之和 = 1.0（{name}）",
                ok,
                f"实际 {s}",
            )

        # ── 8. 字段完整性 + 与引擎定义一致 ────────────────────────────
        rows = await fetchall(
            "SELECT code, l1_code, l2_code, l3_name, category, weight, base_score, "
            "version, status, sort_order FROM indicator_definition "
            "WHERE status='active' AND version=1 ORDER BY sort_order"
        )
        l2_codes = {r[0] for r in l2_rows}
        l2_parent = {r[0]: r[2] for r in l2_rows}  # l2_code -> l1_code

        bad_category = [r for r in rows if r[4] not in ("data_driven", "evidence_based", "policy_driven")]
        ck.check("category 取值合法", not bad_category, f"异常 {bad_category}")

        bad_weight = [r for r in rows if r[5] is None]
        ck.check("weight 均非空", not bad_weight)

        bad_base = [r[0] for r in rows if r[6] is None or not (0 <= int(r[6]) <= 100)]
        ck.check("base_score 在 0-100", not bad_base, f"异常 {bad_base}")

        bad_l1 = [r[0] for r in rows if r[1] not in l1_map]
        bad_l2 = [r[0] for r in rows if r[2] not in l2_codes]
        bad_l2_parent = [r[0] for r in rows if l2_parent.get(r[2]) != r[1]]
        ck.check("l1_code 均指向一级维度", not bad_l1, f"异常 {bad_l1}")
        ck.check("l2_code 均指向二级维度", not bad_l2, f"异常 {bad_l2}")
        ck.check("l2 归属与 l1 一致", not bad_l2_parent, f"异常 {bad_l2_parent}")

        sort_orders = [r[9] for r in rows]
        ck.check("sort_order 1..34 无重复", sorted(sort_orders) == list(range(1, 35)),
                 f"实际 {sorted(sort_orders)}")

        # 与 34 引擎定义逐项比对（code / l3_name / category）
        engine_map = {d["id"]: d for d in INDICATOR_DEFINITIONS}
        db_map = {r[0]: r for r in rows}
        missing = [c for c in engine_map if c not in db_map]
        extra = [c for c in db_map if c not in engine_map]
        ck.check("指标编码集合与引擎一致", not missing and not extra,
                 f"缺失 {missing} 多余 {extra}")

        name_mismatch = [
            (c, db_map[c][3], engine_map[c]["l3"])
            for c in engine_map if c in db_map and db_map[c][3] != engine_map[c]["l3"]
        ]
        ck.check("l3_name 与引擎一致", not name_mismatch, f"不一致 {name_mismatch}")

        cat_mismatch = [
            (c, db_map[c][4], engine_map[c]["category"])
            for c in engine_map if c in db_map and db_map[c][4] != engine_map[c]["category"]
        ]
        ck.check("category 与引擎一致", not cat_mismatch, f"不一致 {cat_mismatch}")

    await engine.dispose()
    return ck.summary()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
