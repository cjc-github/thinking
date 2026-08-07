from __future__ import annotations

import time
from typing import Any, Callable, Optional

from models import (
    AssetType,
    Checkpoint,
    CoverageStatus,
    EvidenceClaim,
    FindingCandidate,
    RunEvent,
    EventLevel,
    EventType,
)
from schemas import AgenticLoopOutput, CheckpointResultClaim, LoopContext
from state import StateManager


class Supervisor:
    """
    监督层：
    - 校验大模型提交的 Claim 是否合规
    - 控制 Claim → Commit 的转换
    - 是程序与大模型边界的执行者
    """

    def __init__(self, state: StateManager) -> None:
        self.state = state

    def validate_and_commit(
        self,
        output: AgenticLoopOutput,
        context: LoopContext,
    ) -> dict[str, Any]:
        """
        处理大模型一轮的输出：
        1. 接纳新资产 Claim
        2. 校验检测点结果 Claim
        3. 接纳证据 Claim
        4. 确认 Finding 候选
        返回处理摘要。
        """
        result = {
            "new_assets_registered": 0,
            "new_coverage_attached": 0,
            "checkpoints_updated": 0,
            "evidence_committed": 0,
            "findings_confirmed": 0,
            "rejections": [],
        }

        # 1. 接纳新资产 Claim
        for claim_data in output.new_asset_claims:
            try:
                claim = self._parse_asset_claim(claim_data)
                if claim:
                    asset = self.state.register_claim(claim)
                    result["new_assets_registered"] += 1

                    # 为新资产自动挂载适用的检测点
                    applicable_checkpoints = self.state.get_checkpoints_for_asset_type(
                        claim.asset_type
                    )
                    for cp in applicable_checkpoints:
                        self.state.attach_checkpoint_to_asset(
                            asset.asset_id, cp.check_id
                        )
                        result["new_coverage_attached"] += 1

                    self.state.update_asset_status(
                        asset.asset_id,
                        # 资产已注册且检测点已挂载
                        __import__("models").AssetStatus.CHECKPOINTS_ATTACHED,
                    )
            except Exception as e:
                result["rejections"].append(f"asset_claim rejected: {e}")

        # 2. 处理检测点结果 Claim
        for cr in output.checkpoint_results:
            coverage = self.state.get_coverage(cr.asset_id, cr.check_id)
            if not coverage:
                # 检测点不存在，拒绝
                result["rejections"].append(
                    f"coverage not found for {cr.asset_id}/{cr.check_id}"
                )
                continue

            # 验证 Coverage 状态：只允许从合法状态流转
            valid_transitions = {
                CoverageStatus.NOT_STARTED: {CoverageStatus.IN_PROGRESS, CoverageStatus.PASS, CoverageStatus.FAIL, CoverageStatus.NOT_APPLICABLE, CoverageStatus.NOT_TESTED},
                CoverageStatus.IN_PROGRESS: {CoverageStatus.PASS, CoverageStatus.FAIL, CoverageStatus.NOT_APPLICABLE, CoverageStatus.NOT_TESTED},
                CoverageStatus.PASS: {CoverageStatus.PASS},
                CoverageStatus.FAIL: {CoverageStatus.FAIL},
            }

            allowed = valid_transitions.get(coverage.status, set())
            if cr.status not in allowed:
                result["rejections"].append(
                    f"invalid transition {coverage.status.value} -> {cr.status.value} for {cr.check_id}"
                )
                continue

            # 对于 PASS/FAIL/NOT_APPLICABLE，必须有 Evidence 支撑
            if cr.status in (CoverageStatus.PASS, CoverageStatus.FAIL):
                if not output.evidence_claims:
                    result["rejections"].append(
                        f"checkpoint {cr.check_id} marked as {cr.status.value} without evidence"
                    )
                    continue

            self.state.update_coverage_status(
                cr.asset_id, cr.check_id, cr.status, cr.notes
            )
            result["checkpoints_updated"] += 1

        # 3. 接纳证据 Claim
        for ec_data in output.evidence_claims:
            try:
                ec = EvidenceClaim(**ec_data)
                self.state.commit_evidence(ec)
                result["evidence_committed"] += 1
            except Exception as e:
                result["rejections"].append(f"evidence_claim rejected: {e}")

        # 4. 确认 Finding 候选
        for fc_data in output.finding_candidates:
            try:
                fc = FindingCandidate(**fc_data)
                # 验证关联的检测点必须为 FAIL
                coverage = self.state.get_coverage(fc.asset_id, fc.check_id)
                if not coverage or coverage.status != CoverageStatus.FAIL:
                    result["rejections"].append(
                        f"finding candidate rejected: checkpoint {fc.check_id} not in FAIL state"
                    )
                    continue
                self.state.confirm_finding(fc)
                result["findings_confirmed"] += 1
            except Exception as e:
                result["rejections"].append(f"finding_candidate rejected: {e}")

        return result

    def _parse_asset_claim(self, data: dict[str, Any]):
        from models import AssetClaim, AssetType

        # 确保 asset_type 合法
        at = data.get("asset_type", "")
        if isinstance(at, str):
            try:
                data["asset_type"] = AssetType(at)
            except ValueError:
                return None
        elif isinstance(at, AssetType):
            pass
        else:
            return None

        return AssetClaim(**data)


class AssessmentLoopRunner:
    """
    Agentic Security Assessment Loop 调度器。
    这是整个系统的核心循环引擎。
    """

    def __init__(
        self,
        run_id: str,
        target_id: str,
        state: StateManager,
        supervisor: Supervisor,
        model_executor: Callable[[LoopContext], AgenticLoopOutput],
    ) -> None:
        self.run_id = run_id
        self.target_id = target_id
        self.state = state
        self.supervisor = supervisor
        self.model_executor = model_executor
        self.iteration = 0
        self._running = False

    def run(self) -> dict[str, Any]:
        """
        启动 Agentic Security Assessment Loop。
        直到所有检测点完成或达到最大迭代次数。
        """
        self._running = True
        self.state._emit_event(
            EventType.RUN_STARTED,
            level=EventLevel.INFO,
            message=f"Run {self.run_id} started for target {self.target_id}",
        )

        while self._running:
            self.iteration += 1
            self.state._emit_event(
                EventType.LOOP_ITERATION_STARTED,
                level=EventLevel.INFO,
                message=f"Loop iteration {self.iteration} started",
                metadata={"iteration": self.iteration},
            )

            # 1. 构建上下文
            context = self._build_context()

            # 2. 检查终止条件
            if not context.should_continue:
                self.state._emit_event(
                    EventType.LOOP_ITERATION_COMPLETED,
                    level=EventLevel.INFO,
                    message=f"Loop terminated after {self.iteration} iterations (all coverage complete or max iterations)",
                )
                break

            # 3. 调用大模型
            try:
                output = self.model_executor(context)
            except Exception as e:
                self.state._emit_event(
                    EventType.LOOP_ITERATION_COMPLETED,
                    level=EventLevel.ERROR,
                    message=f"Model execution failed: {e}",
                    metadata={"error": str(e)},
                )
                # 失败时继续下一轮（可能重试），或根据策略终止
                if self.iteration >= context.max_iterations:
                    break
                continue

            # 4. 监督层处理输出
            summary = self.supervisor.validate_and_commit(output, context)

            # 5. 记录限制
            for lim in output.limitations:
                self.state._emit_event(
                    EventType.KNOWLEDGE_LOADED,
                    level=EventLevel.WARNING,
                    message=f"Limitation: {lim}",
                    metadata={"iteration": self.iteration},
                )

            # 6. 更新资产状态
            self._update_asset_statuses()

            self.state._emit_event(
                EventType.LOOP_ITERATION_COMPLETED,
                level=EventLevel.INFO,
                message=f"Loop iteration {self.iteration} completed",
                metadata={
                    "new_assets": summary["new_assets_registered"],
                    "checkpoints_updated": summary["checkpoints_updated"],
                    "findings_confirmed": summary["findings_confirmed"],
                    "rejections": len(summary["rejections"]),
                },
            )

        self.state._emit_event(
            EventType.RUN_COMPLETED,
            level=EventLevel.INFO,
            message=f"Run {self.run_id} completed after {self.iteration} iterations",
        )

        return self._build_final_summary()

    def stop(self) -> None:
        self._running = False

    # ── 内部方法 ─────────────────────────────────────────────────

    def _build_context(self) -> LoopContext:
        """构建注入给大模型的上下文。"""
        assets = self.state.get_all_assets()
        coverage_items = self.state.get_all_coverage()

        # 待处理的检测点
        pending = []
        completed = []
        for ci in coverage_items:
            if ci.status in (CoverageStatus.NOT_STARTED, CoverageStatus.IN_PROGRESS):
                pending.append(ci.model_dump())
            else:
                completed.append(ci.model_dump())

        # 判断是否继续
        terminal_statuses = {CoverageStatus.PASS, CoverageStatus.FAIL, CoverageStatus.NOT_APPLICABLE}
        remaining = [ci for ci in coverage_items if ci.status not in terminal_statuses]
        should_continue = len(remaining) > 0 and self.iteration < 10

        return LoopContext(
            run_id=self.run_id,
            iteration=self.iteration,
            target_info={"target_id": self.target_id},
            current_assets=[a.model_dump() for a in assets],
            pending_checkpoints=pending,
            completed_checkpoints=completed,
            confirmed_findings=[f.model_dump() for f in self.state.get_all_findings()],
            max_iterations=10,
            should_continue=should_continue,
        )

    def _update_asset_statuses(self) -> None:
        """根据覆盖度完成情况更新资产状态。"""
        assets = self.state.get_all_assets()
        for asset in assets:
            if self.state.is_asset_coverage_complete(asset.asset_id):
                self.state.update_asset_status(
                    asset.asset_id,
                    __import__("models").AssetStatus.TESTED,
                )

    def _build_final_summary(self) -> dict[str, Any]:
        coverage = self.state.get_all_coverage()
        total = len(coverage)
        passed = sum(1 for c in coverage if c.status == CoverageStatus.PASS)
        failed = sum(1 for c in coverage if c.status == CoverageStatus.FAIL)
        not_tested = sum(1 for c in coverage if c.status == CoverageStatus.NOT_TESTED)
        not_applicable = sum(1 for c in coverage if c.status == CoverageStatus.NOT_APPLICABLE)

        return {
            "run_id": self.run_id,
            "target_id": self.target_id,
            "iterations": self.iteration,
            "assets_count": len(self.state.get_all_assets()),
            "coverage": {
                "total": total,
                "passed": passed,
                "failed": failed,
                "not_tested": not_tested,
                "not_applicable": not_applicable,
            },
            "findings_count": len(self.state.get_all_findings()),
            "findings": [f.model_dump() for f in self.state.get_all_findings()],
            "events_count": len(self.state.get_events()),
        }
