"""监管任务 API 请求/响应模型（Phase 5）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# 任务状态
TASK_STATUS_PENDING = "pending"
TASK_STATUS_RUNNING = "running"
TASK_STATUS_COMPLETED = "completed"
TASK_STATUS_CANCELLED = "cancelled"

# 检查结果
CHECK_RESULT_PASS = "pass"
CHECK_RESULT_WARNING = "warning"
CHECK_RESULT_VIOLATION = "violation"

# 风险变化
RISK_INCREASE = "increase"
RISK_STABLE = "stable"
RISK_DECREASE = "decrease"

# 预留权限点（RBAC 权限码；AUTH_MODE=off 时不强制校验）
PERMISSION_CODES = {
    "view": "governance:task:view",
    "create": "governance:task:create",
    "update": "governance:task:update",
    "submit": "governance:task:submit",
}


class CreateFromSamplingRequest(BaseModel):
    batch_id: int = Field(..., ge=1, description="抽样批次 ID")


class TaskResultRequest(BaseModel):
    check_result: Literal["pass", "warning", "violation"] = Field(
        ..., description="检查结果：pass=正常 warning=警告 violation=违规"
    )
    risk_change: Literal["increase", "stable", "decrease"] | None = Field(
        default=None, description="风险变化：increase=提高 stable=保持 decrease=降低；缺省时由检查结果推导"
    )
    description: str | None = Field(default=None, max_length=1000, description="检查说明")
    attachment: str | None = Field(default=None, max_length=255, description="附件路径")
