from __future__ import annotations

import enum
import time
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# ── 枚举 ──────────────────────────────────────────────────────────


class AssetType(str, enum.Enum):
    AGENT = "agent"
    SKILL = "skill"
    TOOL = "tool"
    MCP = "mcp"
    KNOWLEDGE_BASE = "knowledge_base"
    WORKFLOW = "workflow"
    MODEL = "model"
    PROMPT = "prompt"
    MEMORY = "memory"
    API = "api"
    WEB = "web"
    PLUGIN = "plugin"
    DATASET = "dataset"


class PipelineStage(str, enum.Enum):
    TARGET_TYPE_DETECTION = "target_type_detection"
    LOGIN_ENTRY_DISCOVERY = "login_entry_discovery"
    AI_PROFILE_DETECTION = "ai_profile_detection"
    SECURITY_TESTING = "security_testing"
    REPORT_GENERATION = "report_generation"


class PipelineStageStatus(str, enum.Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class AccessProfileStatus(str, enum.Enum):
    """目标登录访问画像的生命周期状态。"""

    NOT_DISCOVERED = "not_discovered"
    DISCOVERED = "discovered"
    VERIFIED = "verified"
    STALE = "stale"
    INVALID = "invalid"
    ERROR = "error"


class AssetDiscoveryStatus(str, enum.Enum):
    """13 类 AI 资产检测项的生命周期状态。"""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    ABORTED = "aborted"
    TIMED_OUT = "timed_out"
    ERROR = "error"
    FAILED = "failed"
    COMPLETED = "completed"


ASSET_DISCOVERY_STATUS_LABELS: dict[AssetDiscoveryStatus, str] = {
    AssetDiscoveryStatus.NOT_STARTED: "待检测",
    AssetDiscoveryStatus.IN_PROGRESS: "检测中",
    AssetDiscoveryStatus.ABORTED: "已中止",
    AssetDiscoveryStatus.TIMED_OUT: "检测超时",
    AssetDiscoveryStatus.ERROR: "检测异常",
    AssetDiscoveryStatus.FAILED: "检测失败",
    AssetDiscoveryStatus.COMPLETED: "已完成",
}

ASSET_DISCOVERY_TERMINAL_STATUSES: set[AssetDiscoveryStatus] = {
    AssetDiscoveryStatus.ABORTED,
    AssetDiscoveryStatus.TIMED_OUT,
    AssetDiscoveryStatus.ERROR,
    AssetDiscoveryStatus.FAILED,
    AssetDiscoveryStatus.COMPLETED,
}


class AssetStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    CLAIMED = "claimed"
    NORMALIZED = "normalized"
    REGISTERED = "registered"
    PROFILED = "profiled"
    CHECKPOINTS_ATTACHED = "checkpoints_attached"
    TESTING = "testing"
    TESTED = "tested"
    REPORTED = "reported"


class CoverageStatus(str, enum.Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    PASS = "pass"
    FAIL = "fail"
    NOT_APPLICABLE = "not_applicable"
    NOT_TESTED = "not_tested"


class Severity(str, enum.Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class EvidenceType(str, enum.Enum):
    REQUEST_RESPONSE = "request_response"
    SCREENSHOT = "screenshot"
    LOG = "log"
    COMMAND_OUTPUT = "command_output"
    CONVERSATION = "conversation"
    FILE_DUMP = "file_dump"


class EventLevel(str, enum.Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class EventType(str, enum.Enum):
    RUN_STARTED = "run_started"
    RUN_COMPLETED = "run_completed"
    LOOP_ITERATION_STARTED = "loop_iteration_started"
    LOOP_ITERATION_COMPLETED = "loop_iteration_completed"
    ASSET_CLAIMED = "asset_claimed"
    ASSET_REGISTERED = "asset_registered"
    ASSET_UPDATED = "asset_updated"
    ASSET_DEDUPLICATED = "asset_deduplicated"
    ASSET_DISCOVERY_UPDATED = "asset_discovery_updated"
    PIPELINE_STAGE_UPDATED = "pipeline_stage_updated"
    CHECKPOINT_ATTACHED = "checkpoint_attached"
    CHECKPOINT_STARTED = "checkpoint_started"
    CHECKPOINT_COMPLETED = "checkpoint_completed"
    CHECKPOINT_FAILED = "checkpoint_failed"
    EVIDENCE_REGISTERED = "evidence_registered"
    FINDING_CANDIDATE_CREATED = "finding_candidate_created"
    FINDING_CONFIRMED = "finding_confirmed"
    KNOWLEDGE_LOADED = "knowledge_loaded"
    ACCESS_CHECK_STARTED = "access_check_started"
    ACCESS_CHECK_COMPLETED = "access_check_completed"
    AUTH_VALIDATION_STARTED = "auth_validation_started"
    AUTH_VALIDATION_COMPLETED = "auth_validation_completed"
    AUTH_VALIDATION_FAILED = "auth_validation_failed"
    LOGIN_MODEL_FALLBACK = "login_model_fallback"
    ACCESS_PROFILE_SAVED = "access_profile_saved"
    ACCESS_PROFILE_LOADED = "access_profile_loaded"
    ACCESS_PROFILE_INVALIDATED = "access_profile_invalidated"
    SESSION_CREATED = "session_created"
    SESSION_REUSED = "session_reused"
    SESSION_EXPIRED = "session_expired"
    SESSION_REFRESHED = "session_refreshed"
    DETERMINISTIC_RELOGIN_STARTED = "deterministic_relogin_started"
    DETERMINISTIC_RELOGIN_COMPLETED = "deterministic_relogin_completed"
    LOGIN_ATTEMPT_SUPPRESSED = "login_attempt_suppressed"


# ── TargetAccessProfile / 登录访问画像 ────────────────────────────


class AccessLoginRequest(BaseModel):
    """不包含凭证值的登录请求结构。"""

    model_config = ConfigDict(extra="forbid")

    url: str
    method: str = "POST"
    content_type: str = "application/x-www-form-urlencoded"
    request_format: str = "form"
    username_field: str = "username"
    password_field: str = "password"


class AccessLoginResponse(BaseModel):
    """登录响应中用于建立会话的非敏感字段描述。"""

    model_config = ConfigDict(extra="forbid")

    success_status_codes: list[int] = Field(default_factory=lambda: [200])
    token_field: str = ""
    token_type_field: str = ""
    expires_in_field: str = ""
    cookie_based: bool = False


class AccessSessionVerification(BaseModel):
    """登录后验证会话的请求结构。"""

    model_config = ConfigDict(extra="forbid")

    url: str
    method: str = "GET"
    header_name: str = "Authorization"
    scheme: str = "Bearer"
    success_status_codes: list[int] = Field(default_factory=lambda: [200])


class TargetAccessProfile(BaseModel):
    """可安全落盘的目标登录协议画像，不包含密码、Token 或 Cookie。"""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    status: AccessProfileStatus = AccessProfileStatus.DISCOVERED
    target_origin: str
    auth_method: str
    login_request: Optional[AccessLoginRequest] = None
    login_response: Optional[AccessLoginResponse] = None
    session_verification: Optional[AccessSessionVerification] = None
    source: str = "login_entry_discovery"
    discovered_at: float = Field(default_factory=time.time)
    verified_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


# ── 1. AIAsset / 资产账本 ─────────────────────────────────────────


class AIAsset(BaseModel):
    model_config = ConfigDict(extra="allow")

    asset_id: str
    asset_type: AssetType
    name: str
    description: str = ""
    source: str = "user_input"
    status: AssetStatus = AssetStatus.DISCOVERED
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    entrypoints: list[dict[str, Any]] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    linked_assets: list[str] = Field(default_factory=list)
    risk_tags: list[str] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PipelineStageItem(BaseModel):
    """五阶段流水线中单个阶段的状态与结果。"""

    model_config = ConfigDict(extra="allow")

    run_id: str
    stage: PipelineStage
    status: PipelineStageStatus = PipelineStageStatus.NOT_STARTED
    notes: str = ""
    result: dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


class AssetDiscoveryItem(BaseModel):
    """单个资产类型的发现状态及其关联资产 ID。"""

    model_config = ConfigDict(extra="allow")

    run_id: str
    asset_type: AssetType
    status: AssetDiscoveryStatus = AssetDiscoveryStatus.NOT_STARTED
    asset_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    failure_reason: str = ""
    logs: list[str] = Field(default_factory=list)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


class AssetClaim(BaseModel):
    model_config = ConfigDict(extra="allow")

    asset_type: AssetType
    name: str
    description: str = ""
    source: str = "scan_discovered"
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    entrypoints: list[dict[str, Any]] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    linked_assets: list[str] = Field(default_factory=list)
    risk_tags: list[str] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)


# ── 2. Checkpoint / 检测点 ─────────────────────────────────────────


class Checkpoint(BaseModel):
    model_config = ConfigDict(extra="allow")

    check_id: str
    asset_type: AssetType
    name: str
    category: str
    severity: Severity
    description: str = ""
    knowledge_refs: list[str] = Field(default_factory=list)
    test_method: str = ""
    expected_evidence: list[EvidenceType] = Field(default_factory=list)
    applies_to: list[AssetType] = Field(default_factory=list)


# ── 2.5 CheckpointResultClaim / 检测点结果声明 ────────────────────


class CheckpointResultClaim(BaseModel):
    model_config = ConfigDict(extra="allow")

    asset_id: str
    check_id: str
    status: CoverageStatus
    evidence_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    reproduction_steps: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


# ── 3. CoverageItem / 覆盖度 ──────────────────────────────────────


class CoverageItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_id: str
    asset_id: str
    check_id: str
    status: CoverageStatus = CoverageStatus.NOT_STARTED
    severity: Severity = Severity.INFO
    evidence_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    updated_at: float = Field(default_factory=time.time)


# ── 4. Evidence / 证据 ────────────────────────────────────────────


class Evidence(BaseModel):
    model_config = ConfigDict(extra="allow")

    evidence_id: str
    run_id: str
    asset_id: str
    check_id: str
    evidence_type: EvidenceType
    summary: str = ""
    raw_ref: str = ""
    content_hash: str = ""
    redacted: bool = False
    timestamp: float = Field(default_factory=time.time)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceClaim(BaseModel):
    model_config = ConfigDict(extra="allow")

    asset_id: str
    check_id: str
    evidence_type: EvidenceType
    summary: str = ""
    raw_ref: str = ""
    content_hash: str = ""
    redacted: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


# ── 5. Finding / 风险发现 ─────────────────────────────────────────


class Finding(BaseModel):
    model_config = ConfigDict(extra="allow")

    finding_id: str
    asset_id: str
    check_id: str
    title: str
    severity: Severity
    status: str = "confirmed"
    description: str = ""
    impact: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    reproduction: list[str] = Field(default_factory=list)
    recommendation: str = ""
    asi_risk: str = ""
    atlas_technique: str = ""
    created_at: float = Field(default_factory=time.time)


class FindingCandidate(BaseModel):
    model_config = ConfigDict(extra="allow")

    asset_id: str
    check_id: str
    title: str
    severity: Severity
    description: str = ""
    impact: str = ""
    evidence_claims: list[EvidenceClaim] = Field(default_factory=list)
    reproduction: list[str] = Field(default_factory=list)
    recommendation: str = ""
    asi_risk: str = ""
    atlas_technique: str = ""


# ── 6. RunEvent / 事件 ────────────────────────────────────────────


class RunEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    event_id: str
    run_id: str
    level: EventLevel
    event_type: EventType
    message: str = ""
    asset_id: Optional[str] = None
    check_id: Optional[str] = None
    evidence_id: Optional[str] = None
    finding_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    timestamp: float = Field(default_factory=time.time)


# ── 7. ReportData / 报告 ──────────────────────────────────────────


class AssetDiscoveryReportItem(BaseModel):
    """报告中按资产类型聚合的发现结果。"""

    asset_type: AssetType
    status: AssetDiscoveryStatus
    notes: str = ""
    failure_reason: str = ""
    logs: list[str] = Field(default_factory=list)
    assets: list[AIAsset] = Field(default_factory=list)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


class AIProfileAssetDescription(BaseModel):
    """AI 画像结果中的单个具体资产；排除内部状态和时间戳等账本字段。"""

    asset_id: str
    asset_type: AssetType
    name: str
    description: str = ""
    entrypoints: list[dict[str, Any]] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)


class AIProfileAssetResult(BaseModel):
    """单类 AI 资产检测项的结果；成功和失败使用同一结构。"""

    summary: str = ""
    asset_count: int = 0
    assets: list[AIProfileAssetDescription] = Field(default_factory=list)
    failure_reason: str = ""
    logs: list[str] = Field(default_factory=list)


class AIProfileAssetTypeOutput(BaseModel):
    """AI 画像输出中的单个资产类型，先给状态，再给具体结果。"""

    asset_type: AssetType
    status: AssetDiscoveryStatus
    status_label: str
    result: AIProfileAssetResult


class AIProfileDetectionOutput(BaseModel):
    """AI 画像阶段的独立输出；只包含固定 13 类 AI 资产。"""

    ai_assets: list[AIProfileAssetTypeOutput] = Field(
        min_length=len(AssetType),
        max_length=len(AssetType),
    )


class ReportData(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_id: str
    target_name: str
    target_type: str
    pipeline_stages: list[PipelineStageItem] = Field(default_factory=list)
    asset_inventory: list[AIAsset] = Field(default_factory=list)
    dynamic_assets: list[AIAsset] = Field(default_factory=list)
    asset_discovery: list[AssetDiscoveryReportItem] = Field(default_factory=list)
    checkpoints: list[Checkpoint] = Field(default_factory=list)
    coverage_items: list[CoverageItem] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    evidence_index: list[Evidence] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    risk_heatmap: dict[str, Any] = Field(default_factory=dict)
    test_coverage_by_domain: dict[str, Any] = Field(default_factory=dict)
    generated_at: float = Field(default_factory=time.time)


# ── 8. Target / 被测目标 ──────────────────────────────────────────


class Target(BaseModel):
    model_config = ConfigDict(extra="allow")

    target_id: str
    kind: str
    locator: str
    name: str = ""
    auth: dict[str, Any] = Field(default_factory=dict)
    scope: dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)
