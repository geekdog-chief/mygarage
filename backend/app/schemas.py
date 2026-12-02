"""Pydantic 模型。NULL 与 0 的区分在这里保证：Optional 字段未提供或为 null 存 NULL，显式 0 存 0。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PowerType = Literal["gasoline", "diesel", "ev", "phev", "hybrid", "other"]
VehicleStatus = Literal["active", "sold", "scrapped", "removed"]
UiLanguage = Literal["zh", "en"]
AttachmentCategory = Literal[
    "vehicles", "invoices", "maintenance", "faults", "repairs", "accidents",
    "insurance", "inspection", "miscellaneous",
]


class VehicleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=100)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    trim: Optional[str] = Field(default=None, max_length=100)
    plate_no: Optional[str] = Field(default=None, max_length=20)
    vin: Optional[str] = Field(default=None, max_length=32)
    power_type: PowerType
    purchase_date: Optional[date] = None
    purchase_odometer: Optional[int] = Field(default=None, ge=0)
    base_price_cents: Optional[int] = Field(default=None, ge=0)
    purchase_tax_cents: Optional[int] = Field(default=None, ge=0)
    registration_fee_cents: Optional[int] = Field(default=None, ge=0)
    first_year_insurance_cents: Optional[int] = Field(default=None, ge=0)
    options_accessories_cents: Optional[int] = Field(default=None, ge=0)
    loan_interest_cents: Optional[int] = Field(default=None, ge=0)
    photo_attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class VehiclePatch(BaseModel):
    """部分更新。只校验实际提交的字段（exclude_unset）。"""

    model_config = ConfigDict(extra="forbid")

    brand: Optional[str] = Field(default=None, min_length=1, max_length=100)
    model: Optional[str] = Field(default=None, min_length=1, max_length=100)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    trim: Optional[str] = Field(default=None, max_length=100)
    plate_no: Optional[str] = Field(default=None, max_length=20)
    vin: Optional[str] = Field(default=None, max_length=32)
    power_type: Optional[PowerType] = None
    purchase_date: Optional[date] = None
    purchase_odometer: Optional[int] = Field(default=None, ge=0)
    base_price_cents: Optional[int] = Field(default=None, ge=0)
    purchase_tax_cents: Optional[int] = Field(default=None, ge=0)
    registration_fee_cents: Optional[int] = Field(default=None, ge=0)
    first_year_insurance_cents: Optional[int] = Field(default=None, ge=0)
    options_accessories_cents: Optional[int] = Field(default=None, ge=0)
    loan_interest_cents: Optional[int] = Field(default=None, ge=0)
    photo_attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: VehicleStatus


class AttachmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    category: AttachmentCategory
    mime_type: Optional[str] = Field(default=None, max_length=100)
    content_base64: str = Field(min_length=1)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: UiLanguage


OdometerSource = Literal["manual", "dashboard_photo", "app_screenshot", "import"]


class OdometerLogIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_date: date
    odometer: int = Field(ge=0)
    source: OdometerSource = "manual"
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class MaintenanceRecordIn(BaseModel):
    """保养记录录入。金额整数分；odometer/amount_cents 可空——NULL=未记录，0=确认零。"""

    model_config = ConfigDict(extra="forbid")

    record_date: date
    odometer: Optional[int] = Field(default=None, ge=0)
    item: str = Field(min_length=1, max_length=200)

    @field_validator("item")
    @classmethod
    def _item_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank_item")
        return v
    amount_cents: Optional[int] = Field(default=None, ge=0)
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class FaultRecordIn(BaseModel):
    """故障记录录入。发现日期不得晚于今天；严重程度与状态用枚举。"""

    model_config = ConfigDict(extra="forbid")

    found_date: date
    odometer: Optional[int] = Field(default=None, ge=0)
    symptom: str = Field(min_length=1, max_length=500)
    initial_diagnosis: Optional[str] = Field(default=None, max_length=500)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    affects_driving: bool = False
    status: Literal["pending", "suspended", "scheduled", "repairing",
                    "resolved", "wontfix"] = "pending"
    expected_date: Optional[date] = None
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("symptom")
    @classmethod
    def _symptom_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank_symptom")
        return v


class FaultStatusPatch(BaseModel):
    """故障状态流转：仅允许状态与预计处理日期，历史字段不可改。"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["pending", "suspended", "scheduled", "repairing",
                    "resolved", "wontfix"]
    expected_date: Optional[date] = None


class RepairRecordIn(BaseModel):
    """维修记录录入。费用整数分；多故障关联 fault_ids 必须属于本车。"""

    model_config = ConfigDict(extra="forbid")

    repair_date: date
    odometer: Optional[int] = Field(default=None, ge=0)
    item: str = Field(min_length=1, max_length=200)
    amount_cents: Optional[int] = Field(default=None, ge=0)
    result: Optional[str] = Field(default=None, max_length=500)
    resolved: bool = True
    recurred: bool = False
    fault_ids: list[str] = Field(default_factory=list)
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("item")
    @classmethod
    def _item_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank_item")
        return v


class ComponentRecordIn(BaseModel):
    """零部件录入。必须经维修或保养记录引用（spec：禁止游离零部件记录）。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    brand: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=100)
    part_position: Optional[str] = Field(default=None, max_length=100)
    unit_price_cents: Optional[int] = Field(default=None, ge=0)
    purchase_channel: Optional[str] = Field(default=None, max_length=200)
    warranty: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=500)
    repair_id: Optional[str] = None
    maintenance_id: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank_name")
        return v


class EnergyRecordIn(BaseModel):
    """能源记录。单价可自动计算：金额与量齐全且未填单价时，服务端算 amount_cents/quantity。"""

    model_config = ConfigDict(extra="forbid")

    energy_time: datetime
    energy_type: Literal["fuel", "charging", "other"]
    amount_cents: Optional[int] = Field(default=None, ge=0)
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: Optional[str] = Field(default=None, max_length=20)
    unit_price: Optional[float] = Field(default=None, ge=0)
    is_full: bool = False
    notes: Optional[str] = Field(default=None, max_length=500)


class InsuranceRecordIn(BaseModel):
    """保险记录。起止日期允许未来（可预购续保），但止期不得早于起期。提醒归 Phase 4。"""

    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1, max_length=200)
    coverage: str = Field(min_length=1, max_length=200)
    policy_no: Optional[str] = Field(default=None, max_length=100)
    start_date: date
    end_date: date
    premium_cents: Optional[int] = Field(default=None, ge=0)
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("company", "coverage")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank")
        return v

    @field_validator("end_date")
    @classmethod
    def _end_after_start(cls, v: date, info) -> date:
        start = info.data.get("start_date")
        if start is not None and v < start:
            raise ValueError("end_before_start")
        return v


class InspectionRecordIn(BaseModel):
    """年检记录。结果 pass/fail；下次到期可空（未通过时下次待定）。提醒归 Phase 4。"""

    model_config = ConfigDict(extra="forbid")

    inspect_date: date
    result: Literal["pass", "fail"]
    next_date: Optional[date] = None
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class AccidentRecordIn(BaseModel):
    """事故记录。描述必填；损失整数分可空；责任/进度为自由文本。"""

    model_config = ConfigDict(extra="forbid")

    accident_date: date
    location: Optional[str] = Field(default=None, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    liability: Optional[str] = Field(default=None, max_length=200)
    loss_cents: Optional[int] = Field(default=None, ge=0)
    counterparty: Optional[str] = Field(default=None, max_length=500)
    progress: Optional[str] = Field(default=None, max_length=500)
    attachment_id: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def _desc_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank_description")
        return v


class DisposalRecordIn(BaseModel):
    """出售/报废处置记录。创建时同事务把车辆状态置为 sold/scrapped。"""

    model_config = ConfigDict(extra="forbid")

    disposal_date: date
    method: Literal["sold", "scrapped"]
    price_cents: Optional[int] = Field(default=None, ge=0)
    party: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = Field(default=None, max_length=500)


EXPENSE_CATEGORIES = {"purchase", "energy", "maintenance", "repair",
                      "insurance", "inspection", "misc", "other"}
INCOME_CATEGORIES = {"sale", "scrap", "other_income"}


class TransactionIn(BaseModel):
    """手工流水录入（杂费等；ref 关联仅自动流水使用，手工强制为空）。"""

    model_config = ConfigDict(extra="forbid")

    vehicle_id: str
    txn_date: date
    direction: Literal["expense", "income"]
    category: str = Field(min_length=1, max_length=30)
    amount_cents: int = Field(ge=1)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("category")
    @classmethod
    def _category_matches_direction(cls, v: str, info) -> str:
        # 审计整改：手工流水只允许杂费/其他/其他收入——purchase/energy/
        # maintenance/repair/insurance/inspection/sale/scrap 全部由业务模块
        # 自动生成，手工录入即重复记账（422 拦截）
        d = info.data.get("direction")
        if d == "expense" and v not in {"misc", "other"}:
            raise ValueError("auto_category_forbidden")
        if d == "income" and v != "other_income":
            raise ValueError("auto_category_forbidden")
        return v


class MaintenanceRuleIn(BaseModel):
    """保养周期规则（spec 十章）。时间/里程双条件，达任一触发；
    厂家参考与用户自定义分开保存（source 字段，互不覆盖）；
    无可靠里程不得凭空推算里程到期日——服务端只用真实 odometer 日志计算。"""

    model_config = ConfigDict(extra="forbid")

    item: str = Field(min_length=1, max_length=200)
    interval_days: Optional[int] = Field(default=None, gt=0)
    interval_km: Optional[int] = Field(default=None, gt=0)
    lead_days: Optional[int] = Field(default=None, ge=0)
    source: Literal["custom", "reference"] = "custom"
    notes: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _at_least_one_interval(self):
        if self.interval_days is None and self.interval_km is None:
            raise ValueError("no_interval")
        return self

    @field_validator("item")
    @classmethod
    def _item_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("blank")
        return v


class MaintenanceRecordPatch(BaseModel):
    """保养记录纠错编辑（2026-12-03 用户批准，仅限保养记录）。
    全字段可选；每次修改写 edit_audits 审计；金额变动联动镜像流水。"""

    model_config = ConfigDict(extra="forbid")

    record_date: date | None = None
    odometer: int | None = None
    item: str | None = None
    amount_cents: int | None = None
    notes: str | None = None
    attachment_id: str | None = None

    @field_validator("item")
    @classmethod
    def _item_not_blank(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("blank")
        return v

class MaintenanceRulePatch(BaseModel):
    """保养规则修改：全部可选，但修改后仍须至少保留一个条件。"""

    model_config = ConfigDict(extra="forbid")

    item: str | None = None
    interval_days: int | None = None
    interval_km: int | None = None
    lead_days: int | None = None
    notes: str | None = None

    @field_validator("item")
    @classmethod
    def _item_not_blank(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("blank")
        return v


class ReminderPatchIn(BaseModel):
    """提醒状态更新：已读/延后/已完成。延后必须带日期；非法跃迁 422。"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["read", "snoozed", "done"]
    snooze_until: Optional[date] = None

    @model_validator(mode="after")
    def _snooze_requires_date(self):
        if self.status == "snoozed" and self.snooze_until is None:
            raise ValueError("snooze_requires_date")
        if self.status != "snoozed" and self.snooze_until is not None:
            raise ValueError("snooze_date_only_for_snooze")
        return self


class AiRecognizeIn(BaseModel):
    """AI 识别请求：单图。"""

    model_config = ConfigDict(extra="forbid")

    attachment_id: str = Field(min_length=1)
    doc_type: str = Field(min_length=1, max_length=40)


class AiBatchIn(BaseModel):
    """批量识别：多图独立、失败互不影响（spec 十六章）。"""

    model_config = ConfigDict(extra="forbid")

    attachment_ids: list[str] = Field(min_length=1, max_length=20)
    doc_type: str = Field(min_length=1, max_length=40)

    @field_validator("attachment_ids")
    @classmethod
    def _no_dupes(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("duplicate_ids")
        return v


class AiResolveIn(BaseModel):
    """确认/取消导入。确认后由用户经业务端点写入，本端点只改状态。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal["cancelled"]  # 审计整改：confirmed 唯一入口为 /commit，
                                  # resolve 只能取消，杜绝绕过事务机制的空确认


class AiCommitIn(BaseModel):
    """AI 导入确认提交：单事务完成业务写入 + 状态翻转（幂等，审计 P1-2）。

    fields 为用户编辑后的候选值；金额一律整数分（后端规范化后不再换算）。
    force=True 仅在重复提示时由用户显式二次确认使用。
    """

    model_config = ConfigDict(extra="forbid")

    vehicle_id: str = Field(min_length=1)
    fields: dict = Field(default_factory=dict)
    force: bool = False


class BackupRestoreIn(BaseModel):
    """恢复请求：文件名必须为 backups 目录下的既有备份（服务端校验+防目录穿越）。"""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=120)
