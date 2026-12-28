"""抽样接口请求模型（Phase 3）。"""

from __future__ import annotations

from pydantic import BaseModel, Field, StrictInt, field_validator


class BlacklistSamplingRequest(BaseModel):
    total: int | None = Field(
        default=None,
        ge=1,
        le=100000,
        description="总样本量 N（已废弃：分级比例抽样不再设总量上限，保留字段仅为向后兼容）",
    )
    level_ratio: dict[int, float] | None = Field(
        default=None,
        description="等级比例 {1:0.20, 2:0.40, 3:0.60, 4:0.80, 5:1.00}",
    )
    seed: StrictInt | None = Field(default=None, description="随机种子（可复现，必须整数）")

    @field_validator("level_ratio")
    @classmethod
    def _check_level_ratio(cls, v: dict[int, float] | None) -> dict[int, float] | None:
        if v is None:
            return v
        out: dict[int, float] = {}
        for key, val in v.items():
            level = int(key)
            if level not in (1, 2, 3, 4, 5):
                raise ValueError(f"非法风险等级键：{key}（仅支持 1~5）")
            ratio = float(val)
            if not (0.0 <= ratio <= 1.0):
                raise ValueError(f"{level}级抽取比例必须在 0~1 之间（前端百分比请先除以 100）")
            out[level] = ratio
        return out

    @field_validator("seed")
    @classmethod
    def _check_seed(cls, v: int | None) -> int | None:
        if v is not None and not isinstance(v, int):
            raise ValueError("随机种子必须是整数")
        return v


class WhitelistSamplingRequest(BaseModel):
    ratio: float = Field(default=0.1, ge=0, le=1, description="总体抽取比例")
    min_coverage_ratio: float = Field(
        default=0.0, ge=0, le=1, description="最低随机覆盖率（保底）"
    )
    seed: StrictInt | None = Field(default=None, description="随机种子（可复现，必须整数）")

    @field_validator("seed")
    @classmethod
    def _check_seed(cls, v: int | None) -> int | None:
        if v is not None and not isinstance(v, int):
            raise ValueError("随机种子必须是整数")
        return v


class MixedSamplingRequest(BaseModel):
    """联合抽样（P5）：黑名单分级比例 + 白名单 PPS，覆盖刷新当前样本库。"""

    blacklist: BlacklistSamplingRequest = Field(
        default_factory=BlacklistSamplingRequest, description="黑名单分级比例参数"
    )
    whitelist: WhitelistSamplingRequest = Field(
        default_factory=WhitelistSamplingRequest, description="白名单 PPS 参数"
    )
    seed: int | None = Field(default=None, description="统一随机种子（可复现）")


class ConfirmedSampleItem(BaseModel):
    """确认导入的样本行（预览弹窗中用户保留的行）。"""

    subject_name: str = Field(description="主体名称")
    subject_id: str | None = Field(default=None)
    subject_type: str | None = Field(default=None)
    source_type: str = Field(default="black", description="black / white")
    risk_level: int | None = Field(default=None)
    weight: float | None = Field(default=None)
    sample_reason: str | None = Field(default=None)


class MixedConfirmRequest(BaseModel):
    """抽样确认导入：前端预览弹窗剔除后提交的最终样本列表（覆盖刷新样本库）。"""

    items: list[ConfirmedSampleItem] = Field(default_factory=list, description="确认保留的样本行")
    black_level_ratio: dict[int, float] | None = Field(default=None, description="黑名单分级比例（审计留痕）")
    white_ratio: float = Field(default=0.1, ge=0, le=1)
    white_min_coverage: float = Field(default=0.0, ge=0, le=1)
    seed: int | None = Field(default=None)


class ImportWhitelistExcelRequest(BaseModel):
    """白名单 Excel 导入请求（P5-2）。"""

    file_type: str = Field(..., description="basic=工商基础信息 / shareholder=股东信息 / listing=上市信息")
