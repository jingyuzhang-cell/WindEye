"""SQLAlchemy ORM models for user, role, permission, and audit log tables.

All 8 tables defined as declarative Base models.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger, Column, DateTime, ForeignKey, Index, Integer,
    JSON, Numeric, SmallInteger, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


# ── sys_user ─────────────────────────────────────────────────────────

class SysUser(Base):
    __tablename__ = "sys_user"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, unique=True, comment="用户名")
    password_hash = Column(String(256), nullable=False, comment="bcrypt 哈希")
    real_name = Column(String(64), nullable=True, comment="真实姓名")
    email = Column(String(128), nullable=True)
    phone = Column(String(32), nullable=True)
    avatar = Column(String(512), nullable=True)
    department = Column(String(128), nullable=True, comment="部门")
    status = Column(SmallInteger, nullable=False, default=1, comment="1=active 0=disabled 2=locked")
    failed_login_count = Column(SmallInteger, nullable=False, default=0, comment="连续登录失败次数")
    locked_until = Column(DateTime, nullable=True, comment="锁定到期时间")
    last_login_at = Column(DateTime, nullable=True)
    last_login_ip = Column(String(64), nullable=True)
    password_updated_at = Column(DateTime, nullable=True, comment="最近修改密码时间")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(BigInteger, nullable=True, comment="创建者 user_id")
    updated_by = Column(BigInteger, nullable=True, comment="修改者 user_id")
    deleted = Column(SmallInteger, nullable=False, default=0, comment="0=正常 1=已删除")


# ── sys_role ─────────────────────────────────────────────────────────

class SysRole(Base):
    __tablename__ = "sys_role"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    role_code = Column(String(64), nullable=False, unique=True, comment="admin/user")
    role_name = Column(String(128), nullable=False, comment="管理员/普通用户")
    description = Column(Text, nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
    status = Column(SmallInteger, nullable=False, default=1, comment="1=active 0=disabled")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── sys_permission ────────────────────────────────────────────────────

class SysPermission(Base):
    __tablename__ = "sys_permission"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    perm_code = Column(String(128), nullable=False, unique=True, comment="module:resource:action")
    perm_name = Column(String(256), nullable=False, comment="权限中文名称")
    perm_type = Column(String(16), nullable=False, comment="page/button/api/data")
    parent_id = Column(BigInteger, nullable=True, comment="父权限ID，用于树形结构")
    resource_path = Column(String(512), nullable=True, comment="API路径或前端路由")
    http_method = Column(String(32), nullable=True, comment="GET/POST/PUT/PATCH/DELETE/*")
    sort_order = Column(Integer, nullable=False, default=0)
    status = Column(SmallInteger, nullable=False, default=1, comment="1=active 0=disabled")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── sys_role_permission ───────────────────────────────────────────────

class SysRolePermission(Base):
    __tablename__ = "sys_role_permission"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    role_id = Column(BigInteger, ForeignKey("sys_role.id", ondelete="CASCADE"), nullable=False)
    permission_id = Column(BigInteger, ForeignKey("sys_permission.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("role_id", "permission_id", name="idx_role_perm"),
        Index("idx_rp_role_id", "role_id"),
        Index("idx_rp_perm_id", "permission_id"),
    )


# ── sys_user_role ─────────────────────────────────────────────────────

class SysUserRole(Base):
    __tablename__ = "sys_user_role"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.id", ondelete="CASCADE"), nullable=False)
    role_id = Column(BigInteger, ForeignKey("sys_role.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "role_id", name="idx_user_role"),
        Index("idx_ur_user_id", "user_id"),
        Index("idx_ur_role_id", "role_id"),
    )


# ── sys_operation_log ─────────────────────────────────────────────────

class SysOperationLog(Base):
    __tablename__ = "sys_operation_log"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    trace_id = Column(String(64), nullable=True, comment="关联 API 调用日志")
    user_id = Column(BigInteger, nullable=True, comment="操作人 user_id")
    username = Column(String(64), nullable=True, comment="冗余字段，保留历史用户名")
    operation_type = Column(String(64), nullable=False, comment="LOGIN/LOGOUT/CREATE_USER/...")
    operation_name = Column(String(128), nullable=True, comment="操作中文描述")
    resource_type = Column(String(64), nullable=True, comment="user/role/permission/report/config/data")
    resource_id = Column(String(128), nullable=True, comment="操作对象标识")
    request_method = Column(String(16), nullable=True)
    request_path = Column(String(512), nullable=True)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(512), nullable=True)
    before_data = Column(JSON, nullable=True, comment="变更前快照（脱敏后）")
    after_data = Column(JSON, nullable=True, comment="变更后快照（脱敏后）")
    result = Column(String(16), nullable=False, default="SUCCESS", comment="SUCCESS/FAILURE")
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True, comment="操作耗时")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_ol_user_id", "user_id"),
        Index("idx_ol_operation_type", "operation_type"),
        Index("idx_ol_created_at", "created_at"),
        Index("idx_ol_trace_id", "trace_id"),
        Index("idx_ol_result", "result"),
    )


# ── sys_api_log ───────────────────────────────────────────────────────

class SysApiLog(Base):
    __tablename__ = "sys_api_log"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    trace_id = Column(String(64), nullable=True)
    user_id = Column(BigInteger, nullable=True)
    username = Column(String(64), nullable=True)
    method = Column(String(16), nullable=False, comment="GET/POST/PUT/PATCH/DELETE")
    path = Column(String(512), nullable=False, comment="请求路径")
    query_string = Column(String(1024), nullable=True)
    status_code = Column(Integer, nullable=False)
    success = Column(SmallInteger, nullable=False, default=1, comment="0=错误 1=成功")
    latency_ms = Column(Integer, nullable=False, comment="请求耗时（毫秒）")
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(512), nullable=True)
    request_summary = Column(JSON, nullable=True, comment="请求摘要（脱敏后）")
    response_summary = Column(JSON, nullable=True, comment="响应摘要")
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_al_trace_id", "trace_id"),
        Index("idx_al_user_id", "user_id"),
        Index("idx_al_path", "path"),
        Index("idx_al_status_code", "status_code"),
        Index("idx_al_created_at", "created_at"),
        Index("idx_al_latency_ms", "latency_ms"),
        Index("idx_al_success", "success"),
    )


# ── sys_config ────────────────────────────────────────────────────────

class SysConfig(Base):
    __tablename__ = "sys_config"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    config_key = Column(String(128), nullable=False, unique=True, comment="配置键")
    config_value = Column(Text, nullable=False, comment="配置值")
    description = Column(String(512), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── blacklist（风险监管黑名单，五级）────────────────────────────────────

class Blacklist(Base):
    __tablename__ = "blacklist"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_id = Column(String(64), nullable=True, comment="图谱节点 ID（手动录入可为空）")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    subject_type = Column(String(32), nullable=True, default="COMPANY", comment="COMPANY/PERSON/EVENT")
    risk_level = Column(SmallInteger, nullable=False, default=1, comment="风险等级 1-5（Ⅰ低→Ⅴ高）")
    risk_score = Column(Numeric(5, 4), nullable=True, comment="风险评分 0-1")
    reason = Column(String(500), nullable=True, comment="纳入原因")
    source_file = Column(String(255), nullable=True, comment="来源文件（如处罚决定书.pdf）")
    source = Column(String(32), nullable=False, default="manual", comment="auto_analysis/manual/import")
    status = Column(SmallInteger, nullable=False, default=1, comment="1=生效 0=已移出")
    batch_no = Column(String(32), nullable=True, comment="最近一次抽样批次")
    last_checked_at = Column(DateTime, nullable=True, comment="最近检查时间（Phase 5 回流）")
    check_count = Column(Integer, nullable=False, default=0, comment="累计检查次数（Phase 5 回流）")
    # ── 自动分析溯源（一键分析写入 auto_analysis 时保存"为什么进去"）──
    inner_code = Column(String(64), nullable=True, comment="企业内码（幂等键来源）")
    identity_key = Column(String(255), nullable=False, default="", comment="业务幂等键 inner_code 或 NAME:规范化主体名")
    analysis_id = Column(String(64), nullable=True, comment="来源分析 ID（governance_analysis.analysis_id）")
    event_id = Column(String(64), nullable=True, comment="触发风险事件节点 ID")
    community_score = Column(Numeric(5, 4), nullable=True, comment="群体异常得分 0-1")
    transmission_score = Column(Numeric(5, 4), nullable=True, comment="传导路径得分 0-1")
    algorithm_version = Column(String(32), nullable=True, comment="算法版本")
    threshold_version = Column(String(32), nullable=True, comment="阈值版本")
    evidence_summary = Column(String(500), nullable=True, comment="证据摘要（路径/群体/事件）")
    source_attributes = Column(JSON, nullable=True, comment="来源属性快照（协同监管分析/图谱节点属性，供黑名单详情展示）")
    created_by = Column(String(64), nullable=True, comment="操作人")
    updated_by = Column(String(64), nullable=True, comment="修改人")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_bl_subject_name", "subject_name"),
        Index("idx_bl_risk_level", "risk_level"),
        Index("idx_bl_status", "status"),
        Index("idx_bl_source", "source"),
        Index("idx_bl_identity_key", "identity_key", unique=True),
    )


# ── whitelist（白名单，PPS 抽样用）────────────────────────────────────

class Whitelist(Base):
    __tablename__ = "whitelist"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_id = Column(String(64), nullable=True, comment="图谱节点 ID（手动录入可为空）")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    inner_code = Column(String(64), nullable=True, comment="企业内码（上市公司主键，手动录入可为空）")
    stock_code = Column(String(16), nullable=True, comment="证券代码（仅单一证券时回填）")
    subject_type = Column(String(32), nullable=True, default="COMPANY", comment="COMPANY/PERSON/EVENT")
    weight = Column(Numeric(5, 4), nullable=True, comment="PPS 抽样权重")
    sampled_times = Column(Integer, nullable=False, default=0, comment="历史被抽查次数")
    last_checked_at = Column(DateTime, nullable=True, comment="最近检查时间")
    reason = Column(String(500), nullable=True, comment="纳入原因")
    source = Column(String(32), nullable=False, default="manual", comment="auto_analysis/manual/import")
    status = Column(SmallInteger, nullable=False, default=1, comment="1=生效 0=已移出")
    created_by = Column(String(64), nullable=True, comment="操作人")
    updated_by = Column(String(64), nullable=True, comment="修改人")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_wl_subject_name", "subject_name"),
        Index("idx_wl_inner_code", "inner_code", unique=True),
        Index("idx_wl_status", "status"),
        Index("idx_wl_sampled_times", "sampled_times"),
    )


# ── sampling_batch（抽样批次）──────────────────────────────────────────

class SamplingBatch(Base):
    __tablename__ = "sampling_batch"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    batch_no = Column(String(64), nullable=False, unique=True, comment="批次唯一编号")
    sample_type = Column(String(20), nullable=False, comment="black/white")
    sample_method = Column(String(32), nullable=False, comment="level_ratio/pps")
    params = Column(JSON, nullable=True, comment="参数快照（等级比例/总体比例/种子）")
    sample_count = Column(Integer, nullable=False, default=0, comment="抽中数量")
    status = Column(String(16), nullable=False, default="success", comment="running/success/failed")
    created_by = Column(String(64), nullable=True, comment="操作人")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_sb_batch_no", "batch_no"),
        Index("idx_sb_sample_type", "sample_type"),
        Index("idx_sb_created_at", "created_at"),
    )


# ── sampling_result（抽样结果明细）────────────────────────────────────

class SamplingResult(Base):
    __tablename__ = "sampling_result"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    batch_id = Column(BigInteger, nullable=False, index=True, comment="关联批次 ID")
    subject_id = Column(String(64), nullable=True, comment="图谱节点 ID")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    subject_type = Column(String(32), nullable=True, comment="COMPANY/PERSON/EVENT")
    risk_level = Column(SmallInteger, nullable=True, comment="抽中时风险等级（黑名单）")
    weight = Column(Numeric(5, 4), nullable=True, comment="PPS 最终权重（白名单）")
    probability = Column(Numeric(10, 6), nullable=True, comment="入选概率")
    selected_reason = Column(String(200), nullable=True, comment="抽样原因")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_sr_batch_id", "batch_id"),
        Index("idx_sr_subject_name", "subject_name"),
    )


# ── supervision_task（监管任务，Phase 5）───────────────────────────────

class SupervisionTask(Base):
    __tablename__ = "supervision_task"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    task_no = Column(String(64), nullable=False, unique=True, comment="任务唯一编号")
    batch_id = Column(BigInteger, nullable=True, index=True, comment="来源抽样批次 ID")
    subject_id = Column(String(64), nullable=True, comment="图谱节点 ID")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    task_type = Column(String(20), nullable=False, default="black", comment="black/white")
    risk_level = Column(SmallInteger, nullable=True, comment="风险等级 1-5（黑名单任务）")
    status = Column(String(16), nullable=False, default="pending", comment="pending/running/completed/cancelled")
    handler = Column(String(64), nullable=True, comment="承办人")
    deadline = Column(DateTime, nullable=True, comment="办理期限")
    created_by = Column(String(64), nullable=True, comment="操作人")
    updated_by = Column(String(64), nullable=True, comment="修改人")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_st_status", "status"),
        Index("idx_st_batch_id", "batch_id"),
        Index("idx_st_subject_name", "subject_name"),
        Index("idx_st_risk_level", "risk_level"),
    )


# ── supervision_result（监管检查结果，Phase 5）─────────────────────────

class SupervisionResult(Base):
    __tablename__ = "supervision_result"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    task_id = Column(BigInteger, nullable=False, index=True, comment="关联任务 ID")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    check_result = Column(String(16), nullable=False, comment="pass/warning/violation")
    risk_change = Column(String(16), nullable=True, comment="increase/stable/decrease")
    description = Column(String(1000), nullable=True, comment="检查说明")
    attachment = Column(String(255), nullable=True, comment="附件路径")
    operator = Column(String(64), nullable=True, comment="录入人")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_sur_task_id", "task_id"),
        Index("idx_sur_check_result", "check_result"),
    )


# ── 白名单详情：工商基础信息（P5-1）────────────────────────────────────

class WlCompanyBasic(Base):
    __tablename__ = "wl_company_basic"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_name = Column(String(255), nullable=False, index=True, comment="企业名称（关联 whitelist）")
    inner_code = Column(String(64), nullable=True, comment="企业内码")
    csrc_code = Column(String(64), nullable=True, comment="中证企业号")
    short_name = Column(String(255), nullable=True, comment="企业简称")
    legal_person = Column(String(64), nullable=True, comment="法定代表人")
    establish_date = Column(String(32), nullable=True, comment="成立日期")
    reg_capital = Column(String(64), nullable=True, comment="注册资本")
    reg_address = Column(String(512), nullable=True, comment="注册地址")
    credit_code = Column(String(64), nullable=True, comment="统一社会信用代码")
    company_status = Column(String(64), nullable=True, comment="公司状态")
    main_business = Column(String(1000), nullable=True, comment="主营业务")
    extra_json = Column(JSON, nullable=True, comment="未映射表头的兜底存储")
    source_file = Column(String(255), nullable=True, comment="来源文件")
    imported_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (Index("idx_wcb_inner_code", "inner_code"),)


# ── 白名单详情：股东信息（P5-1）──────────────────────────────────────

class WlShareholder(Base):
    __tablename__ = "wl_shareholder"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_name = Column(String(255), nullable=False, index=True, comment="上市公司名称（冗余，由内码映射）")
    inner_code = Column(String(64), nullable=True, comment="企业内码")
    holder_name = Column(String(255), nullable=True, comment="股东名称")
    holder_type = Column(String(64), nullable=True, comment="股东类型")
    report_date = Column(String(32), nullable=True, comment="报告时间")
    subscribe_ratio = Column(String(64), nullable=True, comment="认缴出资比例")
    subscribe_amount = Column(String(64), nullable=True, comment="认缴出资金额(万元)")
    paid_amount = Column(String(64), nullable=True, comment="实缴出资金额(万元)")
    extra_json = Column(JSON, nullable=True, comment="未映射表头的兜底存储")
    source_file = Column(String(255), nullable=True, comment="来源文件")
    imported_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (Index("idx_wsh_inner_code", "inner_code"),)


# ── 白名单详情：上市信息（P5-1）──────────────────────────────────────

class WlListingInfo(Base):
    __tablename__ = "wl_listing_info"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_name = Column(String(255), nullable=False, index=True, comment="证券全称（关联 whitelist）")
    company_name = Column(String(255), nullable=True, index=True, comment="企业名称（由内码关联 wl_company_basic 回填，对齐 whitelist）")
    stock_code = Column(String(16), nullable=True, comment="证券代码")
    stock_short_name = Column(String(255), nullable=True, comment="证券简称")
    exchange = Column(String(64), nullable=True, comment="交易市场")
    list_status = Column(String(64), nullable=True, comment="上市状态")
    list_date = Column(String(32), nullable=True, comment="上市日期")
    inner_code = Column(String(64), nullable=True, index=True, comment="企业内码")
    extra_json = Column(JSON, nullable=True, comment="未映射表头的兜底存储")
    source_file = Column(String(255), nullable=True, comment="来源文件")
    imported_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (Index("idx_wli_stock_code", "stock_code"),)


# ── 当前监管样本库（P5-1，每次抽样覆盖刷新，不保留历史）──────────────────

class CurrentSampleLibrary(Base):
    __tablename__ = "current_sample_library"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    subject_name = Column(String(255), nullable=False, index=True, comment="主体名称")
    subject_type = Column(String(32), nullable=True, comment="COMPANY/PERSON/EVENT")
    source_type = Column(String(16), nullable=False, comment="black=黑名单抽取 / white=白名单抽取")
    risk_level = Column(SmallInteger, nullable=True, comment="黑名单主体风险等级 1-5")
    weight = Column(Numeric(5, 4), nullable=True, comment="白名单主体 PPS 权重")
    sample_reason = Column(String(300), nullable=True, comment="抽取原因")
    sample_time = Column(DateTime, nullable=False, default=datetime.utcnow, comment="生成时间（覆盖刷新）")

    __table_args__ = (
        Index("idx_csl_source_type", "source_type"),
        Index("idx_csl_sample_time", "sample_time"),
    )


# ── 协同治理分析运行（governance_run：分步分析的后端事实记录）─────────────
# 前端只保存 analysisId；Redis 保存运行时步骤状态；MySQL 保存最终运行记录。

class GovernanceAnalysis(Base):
    __tablename__ = "governance_analysis"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    analysis_id = Column(String(64), nullable=False, unique=True, index=True, comment="分析ID gov_YYYYMMDD_xxx")
    username = Column(String(64), nullable=False, index=True, comment="发起用户（多用户隔离）")
    workspace = Column(String(64), nullable=False, default="default", index=True, comment="工作区")
    source = Column(String(64), nullable=False, default="uploaded_docs", comment="数据源")
    current_stage = Column(String(32), nullable=False, default="identify", comment="当前阶段 identify/subgraph/community/transmission/report")
    status = Column(String(16), nullable=False, default="created", comment="created/running/completed/failed")
    data_version = Column(Integer, nullable=False, default=1, comment="数据版本快照")
    steps = Column(JSON, nullable=False, default=dict, comment="各步骤状态 {identify:{status,summary,cached},...}")
    result_ref = Column(String(255), nullable=True, comment="最终结果引用（报告ID等）")
    task_id = Column(BigInteger, nullable=True, comment="关联监管任务 ID（supervision_task.id）")
    subgraph_ref = Column(String(255), nullable=True, comment="证据子图快照 Redis key（evidence:{analysis_id}）")
    subgraph_hash = Column(String(64), nullable=True, comment="证据子图指纹（gov_fingerprint）")
    evidence_package = Column(JSON, nullable=True, comment="证据包摘要（nodes/edges/evidence_chains/risk_paths/compliance_matches 计数与关键字段，不入全量图）")
    community_result = Column(JSON, nullable=True, comment="群体发现结果")
    transmission_result = Column(JSON, nullable=True, comment="风险传导结果")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_ga_user", "username"),
        Index("idx_ga_workspace", "workspace"),
        Index("idx_ga_task_id", "task_id"),
    )


# ── 合规指标维度（一级/二级，权重）────────────────────────────────────

class IndicatorDimension(Base):
    __tablename__ = "indicator_dimension"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    level = Column(String(8), nullable=False, comment="l1/l2")
    code = Column(String(64), nullable=False, unique=True, comment="维度编码")
    name = Column(String(128), nullable=False, comment="维度名称")
    parent_code = Column(String(64), nullable=True, comment="父维度编码（l2 关联 l1）")
    weight = Column(Numeric(10, 6), nullable=True, comment="一级维度权重（l1 之和=1）")
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_idm_level", "level"),
        Index("idx_idm_parent_code", "parent_code"),
    )


# ── 合规指标定义（34 个三级指标，版本化）──────────────────────────────

class IndicatorDefinition(Base):
    __tablename__ = "indicator_definition"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(String(64), nullable=False, comment="三级指标编码（同 34 引擎 id）")
    l1_code = Column(String(64), nullable=False, comment="一级维度编码")
    l2_code = Column(String(64), nullable=False, comment="二级维度编码")
    l3_name = Column(String(255), nullable=False, comment="三级指标名称")
    category = Column(String(32), nullable=False, default="policy_driven", comment="data_driven/evidence_based/policy_driven")
    weight = Column(Numeric(10, 6), nullable=True, comment="三级指标权重（同 l1 内归一，和=1）")
    base_score = Column(SmallInteger, nullable=True, comment="基础分/默认分（0-100）")
    deduction_rules = Column(JSON, nullable=True, comment="扣分规则（Phase 2）")
    bonus_rules = Column(JSON, nullable=True, comment="加分规则（Phase 2）")
    risk_threshold = Column(JSON, nullable=True, comment="风险阈值（Phase 2）")
    evidence_requirement = Column(Text, nullable=True, comment="证据要求")
    law_mapping = Column(JSON, nullable=True, comment="法规映射（Phase 2）")
    version = Column(Integer, nullable=False, default=1, comment="版本号")
    status = Column(String(16), nullable=False, default="active", comment="draft/active/archived")
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("code", "version", name="idx_indef_code_version"),
        Index("idx_indef_l1_code", "l1_code"),
        Index("idx_indef_status", "status"),
    )


# ── 合规评价（一次评价事实）───────────────────────────────────────────

class ComplianceEvaluation(Base):
    __tablename__ = "compliance_evaluation"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), nullable=False, unique=True, comment="评价ID EVL_YYYYMMDDHHMMSS_xxx")
    task_id = Column(BigInteger, nullable=True, comment="关联监管任务 ID")
    analysis_id = Column(String(64), nullable=True, comment="关联协同治理分析 analysis_id")
    subject_id = Column(String(64), nullable=True, comment="图谱节点 ID")
    subject_name = Column(String(255), nullable=False, comment="主体名称")
    total_score = Column(Numeric(5, 2), nullable=True, comment="综合分 0-100")
    risk_level = Column(String(16), nullable=True, comment="风险等级")
    engine_version = Column(String(32), nullable=True, comment="引擎版本")
    indicator_definition_version = Column(Integer, nullable=True, comment="指标定义版本（可追溯，冻结 v1 后新建版本递增）")
    rule_version = Column(Integer, nullable=True, comment="规则版本（Phase 2B 填充）")
    created_by = Column(String(64), nullable=True, comment="评价人")
    evaluated_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="评价时间")

    __table_args__ = (
        Index("idx_cev_task_id", "task_id"),
        Index("idx_cev_analysis_id", "analysis_id"),
        Index("idx_cev_subject_name", "subject_name"),
    )


# ── 指标结果（每指标一行：客观分 + 主观修正审计 + 最终分 + 证据）────────

class IndicatorResult(Base):
    __tablename__ = "indicator_result"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), nullable=False, comment="关联评价 evaluation_id")
    indicator_code = Column(String(64), nullable=False, comment="三级指标编码")
    l1_code = Column(String(64), nullable=True, comment="一级维度编码")
    l2_code = Column(String(64), nullable=True, comment="二级维度编码")
    l3_name = Column(String(255), nullable=True, comment="三级指标名称")
    category = Column(String(32), nullable=True, comment="data_driven/evidence_based/policy_driven")
    objective_score = Column(Numeric(5, 2), nullable=True, comment="客观分 0-100")
    subjective_adjust = Column(Numeric(5, 2), nullable=True, default=0, comment="主观修正 ±10")
    adjustment_reason = Column(String(500), nullable=True, comment="修正原因")
    adjusted_by = Column(String(64), nullable=True, comment="修正人")
    adjusted_at = Column(DateTime, nullable=True, comment="修正时间")
    final_score = Column(Numeric(5, 2), nullable=True, comment="最终分 0-100")
    evidence = Column(Text, nullable=True, comment="证据说明")
    definition_version = Column(Integer, nullable=True, comment="指标定义版本")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("evaluation_id", "indicator_code", name="idx_indr_eval_code"),
        Index("idx_indr_indicator_code", "indicator_code"),
    )


# ── 规则/法规/证据引用（Phase 2 数据驱动规则引擎填充，先建表）──────────

class RuleMatch(Base):
    __tablename__ = "rule_match"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), nullable=False, comment="关联评价 evaluation_id")
    indicator_code = Column(String(64), nullable=False, comment="三级指标编码")
    rule_name = Column(String(255), nullable=True, comment="规则名称")
    deduction = Column(Numeric(5, 2), nullable=True, comment="扣分值")
    matched = Column(SmallInteger, nullable=False, default=0, comment="0=未命中 1=命中")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_rm_evaluation", "evaluation_id"),
        Index("idx_rm_indicator", "indicator_code"),
    )


class LawMatch(Base):
    __tablename__ = "law_match"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), nullable=False, comment="关联评价 evaluation_id")
    indicator_code = Column(String(64), nullable=False, comment="三级指标编码")
    law_name = Column(String(255), nullable=True, comment="法规名称")
    article = Column(String(128), nullable=True, comment="条款")
    matched = Column(SmallInteger, nullable=False, default=0, comment="0=未命中 1=命中")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_lm_evaluation", "evaluation_id"),
        Index("idx_lm_indicator", "indicator_code"),
    )


class EvidenceReference(Base):
    __tablename__ = "evidence_reference"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), nullable=False, comment="关联评价 evaluation_id")
    indicator_code = Column(String(64), nullable=False, comment="三级指标编码")
    evidence_type = Column(String(64), nullable=True, comment="证据类型")
    evidence_ref = Column(String(512), nullable=True, comment="证据引用")
    description = Column(Text, nullable=True, comment="证据描述")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_er_evaluation", "evaluation_id"),
        Index("idx_er_indicator", "indicator_code"),
    )
