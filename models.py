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
    CHECKPOINT_ATTACHED = "checkpoint_attached"
    CHECKPOINT_STARTED = "checkpoint_started"
    CHECKPOINT_COMPLETED = "checkpoint_completed"
    CHECKPOINT_FAILED = "checkpoint_failed"
    EVIDENCE_REGISTERED = "evidence_registered"
    FINDING_CANDIDATE_CREATED = "finding_candidate_created"
    FINDING_CONFIRMED = "finding_confirmed"
    KNOWLEDGE_LOADED = "knowledge_loaded"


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


class ReportData(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_id: str
    target_name: str
    target_type: str
    asset_inventory: list[AIAsset] = Field(default_factory=list)
    dynamic_assets: list[AIAsset] = Field(default_factory=list)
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
