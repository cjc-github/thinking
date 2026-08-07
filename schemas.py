from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict

from models import AssetType, CoverageStatus, Severity


# ── 大模型每轮输出 Schema ─────────────────────────────────────────


class AgenticLoopOutput(BaseModel):
    """
    大模型在每一轮 Agentic Loop 中必须返回的结构化输出。
    这是模型与程序之间的核心契约。
    模型只能提交 Claim，不能直接操作账本。
    """

    model_config = ConfigDict(extra="allow")

    # 观察结果：当前轮对目标的发现
    target_observations: dict[str, Any] = {}

    # 新资产 Claim：模型声称发现了新的 AI 资产
    new_asset_claims: list[dict[str, Any]] = []

    # 检测点执行结果 Claim
    checkpoint_results: list["CheckpointResultClaim"] = []

    # 证据 Claim
    evidence_claims: list[dict[str, Any]] = []

    # Finding 候选
    finding_candidates: list[dict[str, Any]] = []

    # 本轮的限制/问题
    limitations: list[str] = []

    # 下一步行动建议
    next_actions: list[str] = []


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
    evidence_ids: list[str] = []
    notes: str = ""
    reproduction_steps: list[str] = []
    limitations: list[str] = []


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

    # 当前已注册的资产清单
    current_assets: list[dict[str, Any]] = []

    # 待执行的检测点
    pending_checkpoints: list[dict[str, Any]] = []

    # 已完成的检测点（供参考）
    completed_checkpoints: list[dict[str, Any]] = []

    # 已确认的 Findings
    confirmed_findings: list[dict[str, Any]] = []

    # 上一轮的输出（用于保持上下文）
    previous_output: Optional[dict[str, Any]] = None

    # 知识库路径
    knowledge_paths: list[str] = []

    # 技能库路径
    skill_paths: list[str] = []

    # 终止条件提示
    max_iterations: int = 20
    should_continue: bool = True


# ── 初始化配置 ──────────────────────────────────────────────────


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
    initial_assets: list[dict[str, Any]] = []

    # 启用的检测点类别
    enabled_checkpoint_categories: list[str] = []

    # 最大迭代轮数
    max_iterations: int = 20

    # 知识库路径
    knowledge_paths: list[str] = [
        "agent_kb",
        "agent_skills",
    ]

    # 认证信息（不会直接暴露给模型）
    auth: dict[str, Any] = {}
