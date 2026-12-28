# 10. Neo4j 实体与关系统计（完整清单）

> 统计时间：2026-08-13
> 数据来源：`neo4j://127.0.0.1:7687`（数据库 neo4j），统计脚本 `_archive/verification_scripts/tmp_neo4j_schema_stats.py`（输出 `_archive/verification_scripts/tmp_neo4j_schema_stats.json`）。
> 用途：图谱展示时，节点类型、关系类型、属性字段统一映射为中文显示。

## 一、实体类型（Node Labels）统计

共 **36 个**标签（同一节点可携带多个标签，故标签数之和 > 总节点数）。

| 标签 | 数量 | 中文名 | 字段属性（properties） |
| --- | --- | --- | --- |
| Entity | 1,966,335 | 实体 | AFFILIATION, ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, ENTITY_ROLE, FACTOR_INFO, IS_REVOKE, NODE_ID, N_TYPE, ORGNUM, ORG_FORM, PERIOD_INFO, PERSON_ID, PERSON_NM, POSITION, REGULATOR_NM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_CD, SECURITY_NM, SECURITY_TYPE, STATUS, STATUS_SEC, TIME_ANCHOR, TIME_TYPE, WARNING_NUM, action_type, aliases, compliance_tag, confidence, content, created_at, definition, e_id, e_text, event_category, factor_nm, feature_type, id, keywords, last_seen, name, risk_domain, source, text, title, violation_type, 标准化时间, 標準化時間 |
| NODE | 1,919,874 | 图谱节点 | ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, FACTOR_INFO, IS_REVOKE, NODE_ID, N_TYPE, ORGNUM, ORG_FORM, PERSON_ID, PERSON_NM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_CD, SECURITY_NM, SECURITY_TYPE, STATUS, STATUS_SEC, WARNING_NUM, aliases, id |
| SECURITY | 1,197,935 | 证券 | ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, FACTOR_INFO, IS_REVOKE, NODE_ID, ORGNUM, ORG_FORM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_CD, SECURITY_NM, SECURITY_TYPE, STATUS, STATUS_SEC, WARNING_NUM, id |
| COMPANY | 668,208 | 企业 | ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, FACTOR_INFO, IS_REVOKE, NODE_ID, N_TYPE, ORGNUM, ORG_FORM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_CD, SECURITY_NM, SECURITY_TYPE, STATUS, STATUS_SEC, WARNING_NUM, aliases, created_at, extraction_method, id, kg_id, last_seen, layer, name, source |
| PFUND | 219,619 | 私募基金 | ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, FACTOR_INFO, IS_REVOKE, NODE_ID, ORGNUM, ORG_FORM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_CD, SECURITY_NM, SECURITY_TYPE, STATUS, STATUS_SEC, WARNING_NUM, id |
| PERSON | 99,411 | 人物 | AFFILIATION, NODE_ID, PERSON_ID, PERSON_NM, POSITION, created_at, extraction_method, id, kg_id, last_seen, layer, name, source |
| Action | 11,366 | 操作 | aliases, id, last_seen, name |
| Section | 4,207 | 条款 | content, created_at, extraction_method, id, kg_id, layer, name, source |
| Responsibility | 4,282 | 责任 | id, name |
| PartyWithResponsibility | 3,824 | 责任主体 | id, last_seen, name |
| EVENT | 3,811 | 事件 | PERIOD_INFO, TIME_ANCHOR, action_type, created_at, event_category, extraction_method, id, kg_id, last_seen, layer, name, source, text, title |
| RiskFactor | 2,120 | 风险因子 | compliance_tag, created_at, definition, extraction_method, factor_nm, fallback_generated, fallback_reason, id, keywords, kg_id, last_seen, layer, name, risk_domain, source, violation_type |
| TIME | 1,814 | 时间 | TIME_TYPE, created_at, extraction_method, id, kg_id, last_seen, layer, name, prop, source, text, 标准化时间, 標準化時間 |
| RiskFeature | 1,743 | 风险特征 | compliance_tag, created_at, extraction_method, fallback_generated, feature_type, id, keywords, kg_id, last_seen, layer, name, risk_domain, source |
| Restriction | 1,211 | 限制 | id, name |
| Law | 1,196 | 法律 | id, name |
| RegulatoryAuthority | 1,090 | 监管机构 | id, last_seen, name |
| REGULATOR | 803 | 监管机构 | ENTITY_ROLE, REGULATOR_NM, created_at, extraction_method, id, kg_id, last_seen, layer, name, source |
| PFCOMPANY | 635 | 私募公司 | ALIAS, COMPANY_ID, COMPANY_NM, COMPANY_NM_OLD, COMPANY_TYPE_LIST, FACTOR_INFO, IS_REVOKE, NODE_ID, ORGNUM, ORG_FORM, REG_CAPITAL, REG_CD, REG_DT, RISK_INFO, RISK_LIST, SECINNER_ID, SECURITY_NM, STATUS, STATUS_SEC, WARNING_NUM, id |
| Chapter | 518 | 章节 | id, name |
| PunishmentMeasure | 379 | 处罚措施 | id, name |
| Actor | 232 | 参与主体 | id, last_seen, name |
| Event | 199 | 事件 | created_at, e_id, e_text, extraction_method, id, kg_id, layer, name, source |
| Title | 145 | 标题 | id, name |
| Violation | 89 | 违规行为 | id, name |
| Punishment | 70 | 处罚 | id, name |
| Company | 35 | 企业 | created_at, extraction_method, kg_id, layer, name, source |
| AdvantageHolder | 28 | 优势持有方 | id, name |
| Influence | 26 | 影响 | id, name |
| Regulation | 24 | 法规 | created_at, extraction_method, kg_id, layer, name, source |
| Means | 20 | 手段 | id, name |
| DisadvantageHolder | 19 | 劣势承受方 | id, name |
| Account | 15 | 账户 | id, name |
| Institution | 8 | 机构 | created_at, extraction_method, kg_id, layer, name, source |
| EntityAlias | 4 | 实体别名 | alias, canonical_name, created_at, entity_type, kg_node_id, normalized_alias, source, updated_at |
| Advantage | 3 | 优势 | id, name |

### 实体字段属性中文名映射（去重全集）

| 字段 | 中文名 | 字段 | 中文名 |
| --- | --- | --- | --- |
| AFFILIATION | 关联机构 | ALIAS / aliases / alias | 别名（列表） |
| COMPANY_ID | 企业ID | COMPANY_NM | 公司名称 |
| COMPANY_NM_OLD | 企业曾用名 | COMPANY_TYPE_LIST | 企业类型 |
| ENTITY_ROLE | 实体角色 | FACTOR_INFO | 因子信息 |
| IS_REVOKE | 是否吊销 | NODE_ID / kg_id / kg_node_id / id | 节点/图谱 ID |
| N_TYPE / entity_type | 节点/实体类型 | ORGNUM | 统一社会信用代码 |
| ORG_FORM | 组织形式 | PERIOD_INFO | 期间信息 |
| PERSON_ID | 人员ID | PERSON_NM | 人员姓名 |
| POSITION | 职位 | REGULATOR_NM | 监管机构名称 |
| REG_CAPITAL | 注册资本 | REG_CD | 注册代码 |
| REG_DT | 注册日期 | RISK_INFO | 风险信息 |
| RISK_LIST | 风险列表 | SECINNER_ID | 证券内部ID |
| SECURITY_CD | 证券代码 | SECURITY_NM | 证券名称 |
| SECURITY_TYPE | 证券类型 | STATUS | 状态 |
| STATUS_SEC | 证券状态 | TIME_ANCHOR | 时间锚点 |
| TIME_TYPE | 时间类型 | WARNING_NUM | 预警次数 |
| action_type | 动作类型 | canonical_name | 规范名称 |
| normalized_alias | 规范化别名 | compliance_tag | 合规标签 |
| confidence | 置信度 | content / text / e_text | 内容/文本 |
| created_at | 创建时间 | updated_at | 更新时间 |
| last_seen | 最近出现时间 | definition | 定义 |
| e_id | 事件ID | event_category | 事件分类 |
| extraction_method | 抽取方法 | factor_nm | 因子名称 |
| fallback_generated | 兜底生成 | fallback_reason | 兜底原因 |
| feature_type | 特征类型 | keywords | 关键词 |
| layer | 图谱层级 | name / title | 名称/标题 |
| prop | 属性 | risk_domain | 风险领域 |
| source | 来源 | violation_type | 违规类型 |
| 标准化时间 / 標準化時間 | 标准化时间 | | |

## 二、关系类型（Relationship Types）统计

共 **65 个**关系类型，全部映射中文。

| 关系类型 | 数量 | 中文名 | 关系类型 | 数量 | 中文名 |
| --- | --- | --- | --- | --- | --- |
| MANAGER | 586,207 | 管理 | TRUSTEE | 470,220 | 受托 |
| BRANCH | 363,576 | 分支机构 | ISSUE | 180,019 | 发行 |
| INVEST | 161,459 | 投资 | SUE | 84,625 | 诉讼 |
| WORK | 78,435 | 任职 | JOINDER | 36,275 | 参股 |
| CUSTOMER | 32,918 | 客户 | 执行 | 24,193 | 执行 |
| GUARANTEE | 20,544 | 担保 | 履行 | 14,067 | 履行 |
| CONTROLLER | 12,613 | 控制 | 做出 | 10,333 | 做出 |
| 受限于 | 8,443 | 受限于 | 包含责任方 | 7,294 | 包含责任方 |
| PARTICIPATE_IN | 5,375 | 参与 | 监管 | 4,828 | 监管 |
| 包含 | 4,718 | 包含 | 触发 | 3,263 | 触发 |
| 构成 | 2,822 | 构成 | 包含监管机构 | 2,672 | 包含监管机构 |
| 映射法规 | 2,241 | 映射法规 | 发生于 | 2,072 | 发生于 |
| 依据 | 1,653 | 依据 | 受到 | 1,328 | 受到 |
| 时序 | 1,184 | 时序 | 依照 | 1,051 | 依照 |
| 包含主体 | 666 | 包含主体 | CONSULTANT | 639 | 顾问 |
| SUPPLIER | 544 | 供应商 | 应当 | 449 | 应当 |
| 因果 | 412 | 因果 | 任职 | 372 | 任职 |
| EXECUTES | 229 | 执行 | 条件 | 222 | 条件 |
| 针对 | 191 | 针对 | 处以 | 172 | 处以 |
| 产生 | 152 | 产生 | 实施 | 95 | 实施 |
| RELATED_TO | 67 | 关联 | HOLDS_POSITION | 59 | 任职 |
| REGULATES | 49 | 监管 | 控制 | 42 | 控制 |
| 包含违规主体 | 41 | 包含违规主体 | OCCURRED_AT | 39 | 发生于 |
| TRIGGERS | 31 | 触发 | HAS_RESPONSIBLE_PARTY | 27 | 包含责任方 |
| 需借助 | 24 | 需借助 | 包含受害主体 | 22 | 包含受害主体 |
| 受到处罚 | 21 | 受到处罚 | 反转 | 20 | 反转 |
| FULFILLS | 20 | 履行 | 任職 | 19 | 任职 |
| 旨在导致 | 17 | 旨在导致 | 侵害 | 16 | 侵害 |
| IN_ACCORDANCE_WITH | 16 | 依照 | CONSTITUTES | 14 | 构成 |
| BASED_ON | 11 | 依据 | MAPS_TO_REGULATION | 10 | 映射法规 |
| CONTAINS | 7 | 包含 | 條件 | 5 | 条件 |
| HAS_REGULATOR | 5 | 包含监管机构 | SUBJECT_TO | 5 | 受限于 |
| 具有 | 3 | 具有 | 發生於 | 3 | 发生于 |
| 時序 | 1 | 时序 | | | |

> 关系类型均无附加属性（properties 为空）。

## 三、前端映射实现位置

- 节点类型中文名 / 颜色：`frontend/src/pages/KnowledgeQA/components/graphStyles.ts`
  - `NODE_TYPE_LABELS`（类型 → 中文）
  - `NODE_TYPE_COLORS`（类型 → 颜色）
- 关系类型中文名：`graphStyles.ts` 的 `RELATION_LABELS`，图谱中通过 `resolveRelationLabel()` 统一解析（`EnhancedGraphPanel`、`LegendPanel`、抽屉详情等处均引用）。
- 属性字段中文名：`frontend/src/pages/KnowledgeQA/index.tsx` 的 `ATTRIBUTE_LABELS`（节点详情抽屉"属性信息"区域）。
- 节点显示名优先级（`graphStyles.ts` 的 `getNodeDisplayName`）：
  `COMPANY_NM → PERSON_NM → name → title → zh_name → feature_nm → factor_nm → label → id`，优先取中文名称属性。
