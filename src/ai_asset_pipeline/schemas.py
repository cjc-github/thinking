from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .models import (
    AssetDiscoveryStatus,
    AssetType,
    CoverageStatus,
    PipelineStage,
    PipelineStageStatus,
    Severity,
)


# ── 大模型每轮输出 Schema ─────────────────────────────────────────


class AgenticLoopOutput(BaseModel):
    """
    大模型在每一轮 Agentic Loop 中必须返回的结构化输出。
    这是模型与程序之间的核心契约。
    模型只能提交 Claim，不能直接操作账本。
    """

    model_config = ConfigDict(extra="allow")

    # 观察结果：当前轮对目标的发现
    target_observations: dict[str, Any] = Field(default_factory=dict)

    # 新资产 Claim：模型声称发现了新的 AI 资产
    new_asset_claims: list[dict[str, Any]] = Field(default_factory=list)

    # 五阶段中的当前阶段结果 Claim
    pipeline_stage_results: list["PipelineStageResultClaim"] = Field(default_factory=list)

    # 每个资产类型的发现状态 Claim；资产本体仍通过 new_asset_claims 返回
    asset_discovery_results: list["AssetDiscoveryResultClaim"] = Field(default_factory=list)

    # 检测点执行结果 Claim
    checkpoint_results: list["CheckpointResultClaim"] = Field(default_factory=list)

    # 证据 Claim
    evidence_claims: list[dict[str, Any]] = Field(default_factory=list)

    # Finding 候选
    finding_candidates: list[dict[str, Any]] = Field(default_factory=list)

    # 本轮的限制/问题
    limitations: list[str] = Field(default_factory=list)

    # 下一步行动建议
    next_actions: list[str] = Field(default_factory=list)


class PipelineStageResultClaim(BaseModel):
    """模型对目标类型检测、登录入口探索等阶段的结果声明。"""

    model_config = ConfigDict(extra="allow")

    stage: PipelineStage
    status: PipelineStageStatus
    notes: str = ""
    result: dict[str, Any] = Field(default_factory=dict)


class AssetDiscoveryResultClaim(BaseModel):
    """模型对某一类 AI 资产检测状态和失败信息的声明。"""

    model_config = ConfigDict(extra="allow")

    asset_type: AssetType
    status: AssetDiscoveryStatus
    notes: str = ""
    failure_reason: str = ""
    logs: list[str] = Field(default_factory=list)


class CheckpointResultClaim(BaseModel):
    """
    大模型对某个检测点的执行结果 Claim。
    注意：这只是 Claim，不是最终 Commit。
    状态流转需要经过 Supervisor 验证。
    """

    model_config = ConfigDict(extra="allow")

    asset_id: str
    check_id: str
    status: CoverageStatus
    evidence_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    reproduction_steps: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


# ── 系统注入给大模型的上下文 ─────────────────────────────────────


class LoopContext(BaseModel):
    """
    程序层在每一轮注入给大模型的完整上下文。
    这是驱动 Agentic Loop 的"眼睛"。
    """

    model_config = ConfigDict(extra="allow")

    run_id: str
    iteration: int
    target_info: dict[str, Any]

    # 当前执行阶段，默认使用五阶段中的 AI 画像检测；仍兼容旧 phase 别名。
    execution_phase: str = PipelineStage.AI_PROFILE_DETECTION.value

    # 五阶段总体状态
    pipeline_stage_statuses: list[dict[str, Any]] = Field(default_factory=list)

    # 13 类资产发现状态
    asset_discovery_statuses: list[dict[str, Any]] = Field(default_factory=list)

    # 当前已注册的资产清单
    current_assets: list[dict[str, Any]] = Field(default_factory=list)

    # 待执行的检测点
    pending_checkpoints: list[dict[str, Any]] = Field(default_factory=list)

    # 已完成的检测点（供参考）
    completed_checkpoints: list[dict[str, Any]] = Field(default_factory=list)

    # 已确认的 Findings
    confirmed_findings: list[dict[str, Any]] = Field(default_factory=list)

    # 上一轮的输出（用于保持上下文）
    previous_output: Optional[dict[str, Any]] = None

    # 知识库路径
    knowledge_paths: list[str] = Field(default_factory=list)

    # 技能库路径
    skill_paths: list[str] = Field(default_factory=list)

    # 终止条件提示
    max_iterations: int = 20
    should_continue: bool = True


# ── 初始化配置 ──────────────────────────────────────────────────


class ModelExecutorConfig(BaseModel):
    """大模型执行器配置；未指定 cli_tool 时自动探测 Codex/Claude。"""

    model_config = ConfigDict(extra="forbid")

    cli_tool: Optional[Literal["codex", "claude"]] = None
    model: str = ""
    timeout_seconds: int = Field(default=900, ge=30, le=3600)
    mock_on_failure: bool = False
    show_progress: bool = True
    save_artifacts: bool = True
    artifact_root: str = "runs"
    capture_cli_transcript: bool = True


class LoginEntryDiscoveryConfig(BaseModel):
    """登录入口探索的程序化认证验证配置。"""

    model_config = ConfigDict(extra="forbid")

    validate_provided_auth: bool = True
    request_timeout_seconds: int = Field(default=10, ge=1, le=120)
    verify_tls: bool = True
    user_agent: str = "AI-Asset-Pipeline/AuthValidator"


class AssessmentConfig(BaseModel):
    """
    评估运行的初始配置。
    """

    model_config = ConfigDict(extra="allow")

    # 目标信息
    target_kind: str = "web"
    target_locator: str = ""
    target_name: str = ""

    # 初始资产清单（用户输入）
    initial_assets: list[dict[str, Any]] = Field(default_factory=list)

    # 启用的检测点类别
    enabled_checkpoint_categories: list[str] = Field(default_factory=list)

    # 要执行的阶段；可以只指定其中一个阶段
    enabled_stages: list[PipelineStage] = Field(default_factory=lambda: list(PipelineStage))

    # 登录入口探索先验证已提供的认证信息，验证不通过再调用大模型。
    login_entry_discovery: LoginEntryDiscoveryConfig = Field(
        default_factory=LoginEntryDiscoveryConfig
    )

    # 大模型执行器；cli_tool 为空时保持自动探测。
    model_executor: ModelExecutorConfig = Field(default_factory=ModelExecutorConfig)

    # 最大迭代轮数（每个模型阶段）
    max_iterations: int = 20

    # 运行结束后将状态、事件、模型调用材料和结果文件打包为 ZIP。
    export_run_bundle: bool = True

    # AI 画像阶段的独立结果文件，只包含 13 类资产状态和明细。
    ai_profile_output_file: str = "runs/ai_profile_detection.result.json"

    # 阶段间共享状态文件，可用于分多次单独运行
    state_file: str = "assessment_state.json"
    resume_state: bool = False

    # 知识库路径
    knowledge_paths: list[str] = Field(default_factory=lambda: [
        "agent_kb",
        "agent_skills",
    ])

    # 认证信息仅进入执行上下文，不进入资产报告
    auth: dict[str, Any] = Field(default_factory=dict)
