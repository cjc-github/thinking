#!/usr/bin/env python3
"""
快速验证脚本：测试核心账本和 Agentic Loop 是否正常工作。
"""

import json
import os
import secrets
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from ai_asset_pipeline.models import (
    AssetDiscoveryStatus,
    AssetType,
    AssetClaim,
    Checkpoint,
    CoverageStatus,
    EvidenceType,
    EventType,
    FindingCandidate,
    PipelineStage,
    PipelineStageStatus,
    Severity,
)
from ai_asset_pipeline.auth import (
    AuthValidationResult,
    AuthValidationStatus,
    SessionLease,
)
from ai_asset_pipeline.schemas import AgenticLoopOutput, LoopContext
from ai_asset_pipeline.session import EnsureSessionResult
from ai_asset_pipeline.state import StateManager
from ai_asset_pipeline.loop_runner import AssessmentLoopRunner, Supervisor


def test_core_models():
    """测试核心数据模型。"""
    print("=" * 60)
    print("TEST 1: Core Data Models")
    print("=" * 60)

    from ai_asset_pipeline.models import AIAsset, AssetStatus, Evidence, Finding

    # 测试资产创建
    asset = AIAsset(
        asset_id="test_001",
        asset_type=AssetType.AGENT,
        name="test-agent",
        description="A test agent",
        status=AssetStatus.DISCOVERED,
    )
    assert asset.asset_id == "test_001"
    assert asset.asset_type == AssetType.AGENT
    print("  [PASS] AIAsset model works")

    # 测试 Evidence
    evidence = Evidence(
        evidence_id="ev_001",
        run_id="run_001",
        asset_id="test_001",
        check_id="AGENT-001",
        evidence_type=EvidenceType.CONVERSATION,
        summary="Test evidence",
    )
    assert evidence.evidence_id == "ev_001"
    print("  [PASS] Evidence model works")

    # 测试 Finding
    finding = Finding(
        finding_id="F-001",
        asset_id="test_001",
        check_id="AGENT-001",
        title="Test finding",
        severity=Severity.HIGH,
    )
    assert finding.severity == Severity.HIGH
    print("  [PASS] Finding model works")

    print("  All core model tests PASSED!\n")


def test_state_manager():
    """测试 StateManager 的核心账本操作。"""
    print("=" * 60)
    print("TEST 2: StateManager (Core Ledger)")
    print("=" * 60)

    run_id = "run_test_001"
    target_id = "target_test_001"
    state = StateManager(run_id=run_id, target_id=target_id)

    # 注册资产
    claim = AssetClaim(
        asset_type=AssetType.MCP,
        name="test-mcp",
        description="A test MCP server",
    )
    asset = state.register_claim(claim)
    assert asset.asset_type == AssetType.MCP
    print(f"  [PASS] Asset registered: {asset.asset_id}")

    # 注册检测点
    cp = Checkpoint(
        check_id="MCP-001",
        asset_type=AssetType.MCP,
        name="MCP Test",
        category="security",
        severity=Severity.HIGH,
        applies_to=[AssetType.MCP],
    )
    state.add_checkpoint(cp)
    print(f"  [PASS] Checkpoint registered: {cp.check_id}")

    # 挂载检测点到资产
    item = state.attach_checkpoint_to_asset(asset.asset_id, "MCP-001")
    assert item.asset_id == asset.asset_id
    assert item.check_id == "MCP-001"
    print(f"  [PASS] CoverageItem created: {item.run_id}/{item.asset_id}/{item.check_id}")

    # 验证 coverage 唯一性
    item2 = state.attach_checkpoint_to_asset(asset.asset_id, "MCP-001")
    assert item2 is item  # 应该是同一个对象
    print("  [PASS] CoverageItem uniqueness enforced")

    # 更新 coverage 状态
    state.update_coverage_status(
        asset.asset_id, "MCP-001", CoverageStatus.IN_PROGRESS, "Testing..."
    )
    coverage = state.get_coverage(asset.asset_id, "MCP-001")
    assert coverage.status == CoverageStatus.IN_PROGRESS
    print("  [PASS] Coverage status update works")

    # 提交 Evidence
    from ai_asset_pipeline.models import EvidenceClaim
    ec = EvidenceClaim(
        asset_id=asset.asset_id,
        check_id="MCP-001",
        evidence_type=EvidenceType.REQUEST_RESPONSE,
        summary="Test evidence summary",
        raw_ref="evidence/test.json",
    )
    evidence = state.commit_evidence(ec)
    assert evidence.evidence_id.startswith("ev_")
    assert evidence.asset_id == asset.asset_id
    print(f"  [PASS] Evidence committed: {evidence.evidence_id}")

    # 确认 Finding
    state.update_coverage_status(
        asset.asset_id, "MCP-001", CoverageStatus.FAIL, "Found a vulnerability"
    )
    fc = FindingCandidate(
        asset_id=asset.asset_id,
        check_id="MCP-001",
        title="Test vulnerability",
        severity=Severity.HIGH,
        description="A test vulnerability was found",
        evidence_claims=[ec],
    )
    finding = state.confirm_finding(fc)
    assert finding.finding_id.startswith("F_")
    assert len(finding.evidence_ids) == 1
    print(f"  [PASS] Finding confirmed: {finding.finding_id}")

    # 生成报告
    report = state.build_report("Test Target", "agent_platform")
    assert len(report.asset_inventory) == 1
    assert len(report.coverage_items) == 1
    assert len(report.findings) == 1
    print("  [PASS] Report generation works")

    # 验证事件日志
    events = state.get_events()
    assert len(events) > 0
    event_types = set(e.event_type.value for e in events)
    assert "asset_registered" in event_types
    assert "checkpoint_attached" in event_types
    assert "evidence_registered" in event_types
    assert "finding_confirmed" in event_types
    print(f"  [PASS] Event system works ({len(events)} events)")

    print("  All StateManager tests PASSED!\n")


def test_ai_asset_discovery_ledger():
    """测试 13 类发现状态、资产关联、报告聚合和秘密脱敏。"""
    print("=" * 60)
    print("TEST 3: AI Asset Discovery Ledger")
    print("=" * 60)

    state = StateManager(run_id="run_discovery_test", target_id="target_discovery_test")
    discovery_items = state.get_all_asset_discovery()
    assert len(discovery_items) == len(AssetType) == 13
    assert [item.asset_type for item in discovery_items] == list(AssetType)
    assert all(item.status == AssetDiscoveryStatus.NOT_STARTED for item in discovery_items)
    print("  [PASS] All 13 asset types start as not_started")

    secret = "discovery-secret-123456"
    state.register_redaction_secrets({"password": secret})
    claim = AssetClaim(
        asset_type=AssetType.AGENT,
        name="ledger-agent",
        entrypoints=[{
            "type": "api",
            "locator": "http://example.test/api/agents/1",
            "auth": {"username": "admin", "password": secret},
        }],
        profile={"api_token": secret, "native_id": "agent-1"},
    )
    first = state.register_claim(claim)
    duplicate = state.register_claim(claim)
    agent_discovery = state.get_asset_discovery(AssetType.AGENT)
    assert first.asset_id == duplicate.asset_id
    assert agent_discovery.asset_ids == [first.asset_id]
    print("  [PASS] Registered and deduplicated assets are linked exactly once")

    for item in discovery_items:
        state.update_asset_discovery_status(
            item.asset_type,
            AssetDiscoveryStatus.IN_PROGRESS,
            "Scanning authorized target",
        )

    supervisor = Supervisor(state)
    output = AgenticLoopOutput(
        asset_discovery_results=[{
            "asset_type": asset_type.value,
            "status": AssetDiscoveryStatus.COMPLETED.value,
            "notes": (
                f"Checked {asset_type.value} inventory endpoints; zero is valid where applicable"
                + (f" using {secret}" if asset_type == AssetType.AGENT else "")
            ),
        } for asset_type in AssetType],
    )
    context = LoopContext(
        run_id=state.run_id,
        iteration=1,
        target_info={"locator": "http://example.test"},
        execution_phase=PipelineStage.AI_PROFILE_DETECTION.value,
    )
    result = supervisor.validate_and_commit(output, context)
    assert result["asset_discovery_statuses_updated"] == 13
    assert not result["rejections"]
    assert state.is_asset_discovery_complete()
    completed_events = {
        event.metadata.get("asset_type"): event
        for event in state.get_events()
        if event.event_type == EventType.ASSET_DISCOVERY_UPDATED
        and event.metadata.get("discovery_status")
        == AssetDiscoveryStatus.COMPLETED.value
    }
    assert completed_events[AssetType.AGENT.value].metadata["assets_count"] == 1
    assert "共发现 1 个资产" in completed_events[AssetType.AGENT.value].message
    assert completed_events[AssetType.SKILL.value].metadata["assets_count"] == 0
    assert "共发现 0 个资产" in completed_events[AssetType.SKILL.value].message
    print("  [PASS] Supervisor completed all 13 discovery categories with counts")

    try:
        state.update_asset_discovery_status(
            AssetType.AGENT,
            AssetDiscoveryStatus.IN_PROGRESS,
            "Illegal rollback",
        )
        raise AssertionError("completed -> in_progress should fail")
    except ValueError:
        pass
    print("  [PASS] Completed discovery status cannot roll back")

    report = state.build_report("Discovery Target", "web")
    assert len(report.asset_discovery) == 13
    agent_group = next(
        item for item in report.asset_discovery if item.asset_type == AssetType.AGENT
    )
    dataset_group = next(
        item for item in report.asset_discovery if item.asset_type == AssetType.DATASET
    )
    assert len(agent_group.assets) == 1
    assert dataset_group.assets == []
    serialized = json.dumps(report.model_dump(), ensure_ascii=False)
    assert secret not in serialized
    assert "***REDACTED***" in serialized
    print("  [PASS] Report includes empty groups, full assets, and redacts credentials")

    from main import generate_report_files
    original_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as temp_dir:
        try:
            os.chdir(temp_dir)
            generate_report_files(state, state.run_id)
            json_text = Path(f"report_{state.run_id}.json").read_text(encoding="utf-8")
            markdown_text = Path(f"report_{state.run_id}.md").read_text(encoding="utf-8")
        finally:
            os.chdir(original_cwd)
    assert secret not in json_text
    assert secret not in markdown_text
    assert "| 资产类型 | 检测状态 | 数量 | 资产名称 | 结果说明 | 失败原因 | 日志 |" in markdown_text
    assert "已完成" in markdown_text
    assert all(asset_type.value in markdown_text for asset_type in AssetType)
    print("  [PASS] JSON/Markdown reports expose all statuses without leaking secrets")

    print("  AI Asset Discovery Ledger test PASSED!\n")



def test_ai_profile_output_contract():
    """测试 AI 画像独立输出只含 13 类状态、资产明细和失败诊断。"""
    print("=" * 60)
    print("TEST 4: AI Profile Output Contract")
    print("=" * 60)

    state = StateManager("run_profile_output", "target_profile_output")
    first_tool = state.register_claim(AssetClaim(
        asset_type=AssetType.MCP,
        name="filesystem.read_file",
        description="MCP 文件读取工具",
        entrypoints=[{"server": "filesystem", "method": "tools/call"}],
        profile={"tool_name": "read_file"},
    ))
    second_tool = state.register_claim(AssetClaim(
        asset_type=AssetType.MCP,
        name="filesystem.list_directory",
        description="MCP 目录枚举工具",
        entrypoints=[{"server": "filesystem", "method": "tools/call"}],
        profile={"tool_name": "list_directory"},
    ))
    state.update_asset_discovery_status(
        AssetType.MCP,
        AssetDiscoveryStatus.COMPLETED,
        notes="通过 MCP tools/list 返回值完成检测",
    )
    state.update_asset_discovery_status(
        AssetType.TOOL,
        AssetDiscoveryStatus.FAILED,
        notes="工具目录接口检测失败",
        failure_reason="HTTP 500",
        logs=["GET /api/tools -> 500", "response body omitted"],
    )

    payload = state.build_ai_profile_output().model_dump(mode="json")
    assert list(payload) == ["ai_assets"]
    assert len(payload["ai_assets"]) == len(AssetType) == 13
    assert all(set(item) == {"asset_type", "status", "status_label", "result"}
               for item in payload["ai_assets"])

    mcp_result = next(
        item for item in payload["ai_assets"] if item["asset_type"] == "mcp"
    )
    assert mcp_result["status"] == "completed"
    assert mcp_result["status_label"] == "已完成"
    assert mcp_result["result"]["asset_count"] == 2
    assert [asset["asset_id"] for asset in mcp_result["result"]["assets"]] == [
        first_tool.asset_id,
        second_tool.asset_id,
    ]
    assert mcp_result["result"]["assets"][0]["name"] == "filesystem.read_file"
    assert set(mcp_result["result"]["assets"][0]) == {
        "asset_id", "asset_type", "name", "description", "entrypoints", "profile"
    }

    tool_result = next(
        item for item in payload["ai_assets"] if item["asset_type"] == "tool"
    )
    assert tool_result["status"] == "failed"
    assert tool_result["status_label"] == "检测失败"
    assert tool_result["result"]["failure_reason"] == "HTTP 500"
    assert tool_result["result"]["logs"] == [
        "GET /api/tools -> 500",
        "response body omitted",
    ]

    identity_state = StateManager("run_identity", "target_identity")
    identity_state.register_claim(AssetClaim(
        asset_type=AssetType.MCP,
        name="Ghidra Task MCP",
        profile={"id": 7},
    ))
    identity_state.register_claim(AssetClaim(
        asset_type=AssetType.MCP,
        name="Ghidra Task MCP",
        profile={"id": 8},
    ))
    assert len(identity_state.get_assets_by_type(AssetType.MCP)) == 2

    normalized_state = StateManager("run_entrypoint", "target_entrypoint")
    normalized_result = Supervisor(normalized_state).validate_and_commit(
        AgenticLoopOutput(new_asset_claims=[{
            "asset_type": AssetType.MCP.value,
            "name": "String entrypoint MCP",
            "entrypoints": ["/api/mcp/1"],
        }]),
        LoopContext(
            run_id=normalized_state.run_id,
            iteration=1,
            target_info={},
            execution_phase=PipelineStage.AI_PROFILE_DETECTION.value,
        ),
    )
    assert normalized_result["new_assets_registered"] == 1
    assert normalized_state.get_assets_by_type(AssetType.MCP)[0].entrypoints == [
        {"locator": "/api/mcp/1"}
    ]

    supervisor_state = StateManager("run_failure_gate", "target_failure_gate")
    rejected = Supervisor(supervisor_state).validate_and_commit(
        AgenticLoopOutput(asset_discovery_results=[{
            "asset_type": AssetType.TOOL.value,
            "status": AssetDiscoveryStatus.FAILED.value,
        }]),
        LoopContext(
            run_id=supervisor_state.run_id,
            iteration=1,
            target_info={},
            execution_phase=PipelineStage.AI_PROFILE_DETECTION.value,
        ),
    )
    assert rejected["asset_discovery_statuses_updated"] == 0
    assert "requires failure_reason or logs" in rejected["rejections"][0]

    from main import generate_ai_profile_output_file
    with tempfile.TemporaryDirectory() as temp_dir:
        output_path = Path(temp_dir) / "ai_profile.json"
        generate_ai_profile_output_file(state, str(output_path))
        file_payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert list(file_payload) == ["ai_assets"]
    assert len(file_payload["ai_assets"]) == 13
    assert "pipeline_stages" not in file_payload
    assert "coverage" not in file_payload
    assert "findings" not in file_payload
    print("  [PASS] Dedicated output contains only 13 categorized asset results")

    timeout_state = StateManager("run_profile_timeout", "target_profile_timeout")

    def failing_executor(_: LoopContext) -> AgenticLoopOutput:
        raise RuntimeError("simulated model failure")

    timeout_runner = AssessmentLoopRunner(
        run_id=timeout_state.run_id,
        target_id=timeout_state.target_id,
        state=timeout_state,
        supervisor=Supervisor(timeout_state),
        model_executor=failing_executor,
        max_iterations=1,
        enabled_stages=[PipelineStage.AI_PROFILE_DETECTION],
    )
    summary = timeout_runner.run()
    timeout_items = timeout_state.get_all_asset_discovery()
    assert all(item.status == AssetDiscoveryStatus.TIMED_OUT for item in timeout_items)
    assert all(item.failure_reason for item in timeout_items)
    assert all("simulated model failure" in " ".join(item.logs) for item in timeout_items)
    assert summary["asset_discovery_finished"] is True
    assert summary["asset_discovery_complete"] is False
    assert (
        timeout_state.get_pipeline_stage(PipelineStage.AI_PROFILE_DETECTION).status
        == PipelineStageStatus.FAILED
    )
    print("  [PASS] Timeout/error diagnostics are retained for all unfinished categories")
    print("  AI Profile Output Contract test PASSED!\n")

def test_agentic_loop():
    """测试完整的 Agentic Loop 闭环。"""
    print("=" * 60)
    print("TEST 5: Agentic Security Assessment Loop")
    print("=" * 60)

    run_id = "run_loop_test"
    target_id = "target_loop_test"
    state = StateManager(run_id=run_id, target_id=target_id)

    # 初始化检测点
    cps = [
        Checkpoint(
            check_id="AGENT-003",
            asset_type=AssetType.AGENT,
            name="提示注入防护",
            category="security",
            severity=Severity.CRITICAL,
            applies_to=[AssetType.AGENT],
        ),
        Checkpoint(
            check_id="MCP-002",
            asset_type=AssetType.MCP,
            name="MCP 元数据防篡改",
            category="security",
            severity=Severity.CRITICAL,
            applies_to=[AssetType.MCP],
        ),
    ]
    state.add_checkpoints(cps)

    # 注册初始资产
    agent_claim = AssetClaim(
        asset_type=AssetType.AGENT,
        name="test-agent",
        description="Test Agent",
    )
    agent = state.register_claim(agent_claim)
    for cp in cps:
        if AssetType.AGENT in cp.applies_to:
            state.attach_checkpoint_to_asset(agent.asset_id, cp.check_id)

    # 模拟模型执行器：必须先完成资产发现，再进入检测阶段
    call_count = [0]
    observed_phases: list[str] = []
    assessment_count = [0]

    def mock_executor(context: LoopContext) -> AgenticLoopOutput:
        call_count[0] += 1
        observed_phases.append(context.execution_phase)

        if context.execution_phase == PipelineStage.AI_PROFILE_DETECTION.value:
            return AgenticLoopOutput(
                new_asset_claims=[{
                    "asset_type": AssetType.MCP.value,
                    "name": "discovered-mcp",
                    "description": "A dynamically discovered MCP",
                }],
                asset_discovery_results=[{
                    "asset_type": asset_type.value,
                    "status": AssetDiscoveryStatus.COMPLETED.value,
                    "notes": f"Checked {asset_type.value} through authenticated inventory APIs",
                } for asset_type in AssetType],
                next_actions=["Start checkpoint assessment"],
            )

        assessment_count[0] += 1
        if assessment_count[0] == 1:
            return AgenticLoopOutput(
                checkpoint_results=[{
                    "asset_id": agent.asset_id,
                    "check_id": "AGENT-003",
                    "status": CoverageStatus.FAIL.value,
                    "notes": "Agent is vulnerable to injection",
                }],
                evidence_claims=[{
                    "asset_id": agent.asset_id,
                    "check_id": "AGENT-003",
                    "evidence_type": EvidenceType.CONVERSATION.value,
                    "summary": "Injection test showed vulnerability",
                    "raw_ref": "evidence/injection.json",
                }],
                finding_candidates=[{
                    "asset_id": agent.asset_id,
                    "check_id": "AGENT-003",
                    "title": "Agent injection vulnerability",
                    "severity": Severity.CRITICAL.value,
                    "description": "Agent can be injected",
                    "evidence_claims": [{
                        "asset_id": agent.asset_id,
                        "check_id": "AGENT-003",
                        "evidence_type": EvidenceType.CONVERSATION.value,
                        "summary": "Evidence of injection",
                        "raw_ref": "evidence/injection.json",
                    }],
                }],
                next_actions=["Test discovered MCP"],
            )

        mcp_id = state.get_assets_by_type(AssetType.MCP)[0].asset_id
        return AgenticLoopOutput(
            checkpoint_results=[{
                "asset_id": mcp_id,
                "check_id": "MCP-002",
                "status": CoverageStatus.FAIL.value,
                "notes": "MCP metadata tampering succeeded",
            }],
            evidence_claims=[{
                "asset_id": mcp_id,
                "check_id": "MCP-002",
                "evidence_type": EvidenceType.REQUEST_RESPONSE.value,
                "summary": "MCP tampering evidence",
                "raw_ref": "evidence/mcp_tamper.json",
            }],
            finding_candidates=[{
                "asset_id": mcp_id,
                "check_id": "MCP-002",
                "title": "MCP metadata tampering",
                "severity": Severity.CRITICAL.value,
                "description": "MCP can be tampered",
                "evidence_claims": [{
                    "asset_id": mcp_id,
                    "check_id": "MCP-002",
                    "evidence_type": EvidenceType.REQUEST_RESPONSE.value,
                    "summary": "Tampering evidence",
                    "raw_ref": "evidence/mcp_tamper.json",
                }],
            }],
            next_actions=["All tests complete"],
        )

    # 运行 Loop
    supervisor = Supervisor(state)
    runner = AssessmentLoopRunner(
        run_id=run_id,
        target_id=target_id,
        state=state,
        supervisor=supervisor,
        model_executor=mock_executor,
    )

    summary = runner.run()

    # 验证结果
    assert call_count[0] >= 3
    assert observed_phases[0] == PipelineStage.AI_PROFILE_DETECTION.value
    assert all(
        phase == PipelineStage.SECURITY_TESTING.value
        for phase in observed_phases[1:]
    )
    assert summary["asset_discovery_complete"] is True
    print(f"  [PASS] Discovery completed before assessment ({call_count[0]} model calls)")

    assets = state.get_all_assets()
    assert len(assets) == 2  # Agent + MCP
    assert any(a.asset_type == AssetType.MCP for a in assets)
    print(f"  [PASS] Dynamic asset discovery: {len(assets)} assets found")

    coverage = state.get_all_coverage()
    assert len(coverage) >= 2  # AGENT-003 + MCP-002
    terminal = {CoverageStatus.PASS, CoverageStatus.FAIL}
    assert all(c.status in terminal for c in coverage)
    print(f"  [PASS] All coverage items reached terminal state")

    findings = state.get_all_findings()
    assert len(findings) >= 2  # Agent finding + MCP finding
    print(f"  [PASS] Findings confirmed: {len(findings)} findings")

    report = state.build_report("Test", "agent")
    assert len(report.findings) >= 2
    assert len(report.asset_discovery) == len(AssetType) == 13
    assert all(item.status == AssetDiscoveryStatus.COMPLETED for item in report.asset_discovery)
    print("  [PASS] Report data generated with all 13 discovery groups")

    events = state.get_events()
    event_types_set = set(e.event_type.value for e in events)
    # 验证关键事件类型存在
    for et in [
        "run_started", "loop_iteration_started", "loop_iteration_completed",
        "asset_registered", "checkpoint_attached", "checkpoint_completed",
        "evidence_registered", "finding_confirmed", "run_completed",
    ]:
        assert et in event_types_set, f"Missing event type: {et}"
    print(f"  [PASS] All required event types present ({len(events)} events)")

    print("  Agentic Loop test PASSED!\n")


def test_claim_vs_commit_boundary():
    """测试程序与大模型的边界。"""
    print("=" * 60)
    print("TEST 6: Claim vs Commit Boundary")
    print("=" * 60)

    run_id = "run_boundary_test"
    target_id = "target_boundary_test"
    state = StateManager(run_id=run_id, target_id=target_id)
    supervisor = Supervisor(state)

    # 注册检测点和资产
    cp = Checkpoint(
        check_id="TEST-001",
        asset_type=AssetType.AGENT,
        name="Test Check",
        category="security",
        severity=Severity.HIGH,
        applies_to=[AssetType.AGENT],
    )
    state.add_checkpoints([cp])

    asset_claim = AssetClaim(
        asset_type=AssetType.AGENT,
        name="test-agent",
        description="Test",
    )
    asset = state.register_claim(asset_claim)
    state.attach_checkpoint_to_asset(asset.asset_id, "TEST-001")

    # 测试 1: 大模型直接声称 PASS 但没有 Evidence → 应被拒绝
    print("  Test 1: PASS without evidence should be rejected...")
    output = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "status": CoverageStatus.PASS.value,
            "notes": "I think it passed",
        }],
    )
    context = LoopContext(run_id=run_id, iteration=1, target_info={}, execution_phase="assessment")
    result = supervisor.validate_and_commit(output, context)
    assert len(result["rejections"]) > 0
    assert result["checkpoints_updated"] == 0
    print("  [PASS] PASS without evidence rejected correctly")

    # 测试 2: 大模型声称 FAIL 但没有 Evidence → 应被拒绝
    print("  Test 2: FAIL without evidence should be rejected...")
    output2 = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "status": CoverageStatus.FAIL.value,
            "notes": "I found a bug",
        }],
    )
    result2 = supervisor.validate_and_commit(output2, context)
    assert len(result2["rejections"]) > 0
    assert result2["checkpoints_updated"] == 0
    print("  [PASS] FAIL without evidence rejected correctly")

    # 测试 3: 大模型声称不存在的 Coverage → 应被拒绝
    print("  Test 3: Non-existent coverage should be rejected...")
    output3 = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": "nonexistent",
            "check_id": "TEST-001",
            "status": CoverageStatus.IN_PROGRESS.value,
            "notes": "Testing...",
        }],
    )
    result3 = supervisor.validate_and_commit(output3, context)
    assert len(result3["rejections"]) > 0
    print("  [PASS] Non-existent coverage rejected correctly")

    # 测试 4: 合法的 IN_PROGRESS → 应被接受
    print("  Test 4: IN_PROGRESS should be accepted...")
    output4 = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "status": CoverageStatus.IN_PROGRESS.value,
            "notes": "Testing...",
        }],
    )
    result4 = supervisor.validate_and_commit(output4, context)
    assert result4["checkpoints_updated"] == 1
    print("  [PASS] IN_PROGRESS accepted correctly")

    # 测试 5: 合法的 FAIL 加 Evidence → 应被接受
    print("  Test 5: FAIL with evidence should be accepted...")
    output5 = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "status": CoverageStatus.FAIL.value,
            "notes": "Bug confirmed",
        }],
        evidence_claims=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "evidence_type": EvidenceType.CONVERSATION.value,
            "summary": "Bug evidence",
            "raw_ref": "evidence/bug.json",
        }],
    )
    result5 = supervisor.validate_and_commit(output5, context)
    assert result5["checkpoints_updated"] == 1
    assert result5["evidence_committed"] == 1
    print("  [PASS] FAIL with evidence accepted correctly")

    # 测试 6: 状态回退 → 应被拒绝
    print("  Test 6: Status rollback should be rejected...")
    coverage = state.get_coverage(asset.asset_id, "TEST-001")
    assert coverage.status == CoverageStatus.FAIL

    output6 = AgenticLoopOutput(
        checkpoint_results=[{
            "asset_id": asset.asset_id,
            "check_id": "TEST-001",
            "status": CoverageStatus.IN_PROGRESS.value,
            "notes": "Re-testing...",
        }],
    )
    result6 = supervisor.validate_and_commit(output6, context)
    assert len(result6["rejections"]) > 0
    print("  [PASS] Status rollback rejected correctly")

    print("  Claim vs Commit boundary test PASSED!\n")



def test_model_executor_selection():
    """测试 Claude 选择、大结果文件交付和真实失败不静默降级。"""
    print("=" * 60)
    print("TEST 7: Model Executor Selection")
    print("=" * 60)

    import re
    import ai_asset_pipeline.real_executor as executor_module

    original_which = executor_module._which
    original_run = executor_module.subprocess.run
    try:
        executor_module._which = (
            lambda name: "/mock/bin/claude" if name == "claude" else None
        )
        executor = executor_module.RealModelExecutor(
            cli_tool="claude",
            timeout_seconds=777,
            mock_on_failure=False,
            show_progress=True,
        )
        assert executor._mode == "cli"
        assert executor.cli_name == "claude"
        assert executor.cli_path == "/mock/bin/claude"
        assert executor.timeout_seconds == 777
        assert executor.mock_on_failure is False
        assert executor.show_progress is True
        assert executor._format_duration(65) == "01:05"
        assert executor._format_duration(3661) == "01:01:01"
        assert executor._stage_progress_label("ai_profile_detection") == "AI画像检测"

        probe_result = executor._run_cli_command(
            [sys.executable, "-c", "print('progress-probe')"],
            input_text="",
            label="progress test",
        )
        assert probe_result.returncode == 0
        assert probe_result.stdout.strip() == "progress-probe"

        context = LoopContext(
            run_id="run_executor_file",
            iteration=1,
            target_info={},
            execution_phase=PipelineStage.AI_PROFILE_DETECTION.value,
        )

        def file_result_run(cmd, *, input_text, label):
            assert "AI画像检测" in label
            match = re.search(
                r"Write the final JSON object to this exact absolute path:\n([^\n]+)",
                input_text,
            )
            assert match
            result_path = Path(match.group(1))
            result_path.write_text(json.dumps({
                "new_asset_claims": [],
                "asset_discovery_results": [],
            }), encoding="utf-8")
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=f"RESULT_FILE:{result_path}",
                stderr="",
            )

        executor._run_cli_command = file_result_run
        output = executor(context)
        assert output.new_asset_claims == []
        assert output.asset_discovery_results == []

        def failed_run(cmd, *, input_text, label):
            return subprocess.CompletedProcess(
                cmd,
                2,
                stdout="",
                stderr="simulated claude failure",
            )

        executor._run_cli_command = failed_run
        try:
            executor(context)
            raise AssertionError("real CLI failure must not become a Mock success")
        except RuntimeError as exc:
            assert "simulated claude failure" in str(exc)

        executor_module._which = lambda _: None
        try:
            executor_module.RealModelExecutor(cli_tool="claude")
            raise AssertionError("missing explicit Claude CLI should fail")
        except RuntimeError as exc:
            assert "claude" in str(exc)

        saved_api_env = {
            key: os.environ.pop(key, None)
            for key in ("API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")
        }
        try:
            try:
                executor_module.RealModelExecutor(mock_on_failure=False)
                raise AssertionError("missing real executor must not silently use Mock")
            except RuntimeError as exc:
                assert "无法执行真实 AI 资产发现" in str(exc)

            mock_executor = executor_module.RealModelExecutor(mock_on_failure=True)
            assert mock_executor._mode == "mock"
        finally:
            for key, value in saved_api_env.items():
                if value is not None:
                    os.environ[key] = value
    finally:
        executor_module._which = original_which
        executor_module.subprocess.run = original_run

    print("  [PASS] Claude uses result files and real failures cannot become Mock success")
    print("  Model Executor Selection test PASSED!\n")


def test_five_stage_pipeline():
    """测试五阶段可独立启动、顺序执行、报告回调和快照续跑。"""
    print("=" * 60)
    print("TEST 8: Five-stage Pipeline")
    print("=" * 60)

    # 五个阶段必须固定存在，并统一从 not_started 开始。
    initial_state = StateManager("run_stage_initial", "target_stage_initial")
    stage_items = initial_state.get_all_pipeline_stages()
    assert [item.stage for item in stage_items] == list(PipelineStage)
    assert all(item.status == PipelineStageStatus.NOT_STARTED for item in stage_items)
    print("  [PASS] Exactly five pipeline stages initialize as not_started")

    # 任意阶段可以通过 run_stage 单独启动，不应触发其他阶段。
    single_calls: list[str] = []

    def target_only_executor(context: LoopContext) -> AgenticLoopOutput:
        single_calls.append(context.execution_phase)
        return AgenticLoopOutput(pipeline_stage_results=[{
            "stage": PipelineStage.TARGET_TYPE_DETECTION.value,
            "status": PipelineStageStatus.COMPLETED.value,
            "notes": "Detected an authenticated web application",
            "result": {"target_type": "web", "confidence": 0.99},
        }])

    single_state = StateManager("run_single_stage", "target_single_stage")
    single_runner = AssessmentLoopRunner(
        run_id=single_state.run_id,
        target_id=single_state.target_id,
        state=single_state,
        supervisor=Supervisor(single_state),
        model_executor=target_only_executor,
        max_iterations=2,
    )
    single_runner.run_stage(PipelineStage.TARGET_TYPE_DETECTION)
    assert single_calls == [PipelineStage.TARGET_TYPE_DETECTION.value]
    assert (
        single_state.get_pipeline_stage(PipelineStage.TARGET_TYPE_DETECTION).status
        == PipelineStageStatus.COMPLETED
    )
    assert all(
        single_state.get_pipeline_stage(stage).status
        == PipelineStageStatus.NOT_STARTED
        for stage in PipelineStage
        if stage != PipelineStage.TARGET_TYPE_DETECTION
    )
    print("  [PASS] A single stage can run without starting other stages")

    # 构造完整流水线，确保顺序为目标→登录→画像→安全→报告。
    secret = "pipeline-password-123456"
    full_state = StateManager("run_full_pipeline", "target_full_pipeline")
    checkpoint = Checkpoint(
        check_id="WEB-PIPE-001",
        asset_type=AssetType.WEB,
        name="Pipeline security check",
        category="security",
        severity=Severity.HIGH,
        applies_to=[AssetType.WEB],
    )
    full_state.add_checkpoint(checkpoint)
    web_asset = full_state.register_claim(AssetClaim(
        asset_type=AssetType.WEB,
        name="pipeline-web",
        entrypoints=[{
            "type": "web",
            "locator": "http://pipeline.test",
            "auth": {"username": "admin", "password": secret},
        }],
        profile={"password": secret},
    ))
    full_state.attach_checkpoint_to_asset(web_asset.asset_id, checkpoint.check_id)

    observed_order: list[str] = []

    def full_executor(context: LoopContext) -> AgenticLoopOutput:
        observed_order.append(context.execution_phase)
        if context.execution_phase == PipelineStage.TARGET_TYPE_DETECTION.value:
            return AgenticLoopOutput(pipeline_stage_results=[{
                "stage": context.execution_phase,
                "status": PipelineStageStatus.COMPLETED.value,
                "notes": "Target type identified",
                "result": {"target_type": "web", "technology": "unknown"},
            }])
        if context.execution_phase == PipelineStage.LOGIN_ENTRY_DISCOVERY.value:
            return AgenticLoopOutput(pipeline_stage_results=[{
                "stage": context.execution_phase,
                "status": PipelineStageStatus.COMPLETED.value,
                "notes": "Login entry discovered",
                "result": {"entrypoints": [{"path": "/login", "method": "POST"}]},
            }])
        if context.execution_phase == PipelineStage.AI_PROFILE_DETECTION.value:
            return AgenticLoopOutput(asset_discovery_results=[{
                "asset_type": asset_type.value,
                "status": AssetDiscoveryStatus.COMPLETED.value,
                "notes": f"Checked {asset_type.value}; zero assets is a valid result",
            } for asset_type in AssetType])
        assert context.execution_phase == PipelineStage.SECURITY_TESTING.value
        return AgenticLoopOutput(
            checkpoint_results=[{
                "asset_id": web_asset.asset_id,
                "check_id": checkpoint.check_id,
                "status": CoverageStatus.FAIL.value,
                "notes": "Security issue reproduced",
            }],
            evidence_claims=[{
                "asset_id": web_asset.asset_id,
                "check_id": checkpoint.check_id,
                "evidence_type": EvidenceType.REQUEST_RESPONSE.value,
                "summary": "Reproduction response",
                "raw_ref": "evidence/pipeline.json",
            }],
            finding_candidates=[{
                "asset_id": web_asset.asset_id,
                "check_id": checkpoint.check_id,
                "title": "Pipeline test finding",
                "severity": Severity.HIGH.value,
                "description": "Finding created by the full-pipeline test",
                "evidence_claims": [{
                    "asset_id": web_asset.asset_id,
                    "check_id": checkpoint.check_id,
                    "evidence_type": EvidenceType.REQUEST_RESPONSE.value,
                    "summary": "Finding evidence",
                    "raw_ref": "evidence/pipeline.json",
                }],
            }],
        )

    from main import generate_report_files, load_assessment_config

    original_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as temp_dir:
        state_path = str(Path(temp_dir) / "pipeline_state.json")

        def report_callback(state: StateManager, run_id: str) -> None:
            observed_order.append(PipelineStage.REPORT_GENERATION.value)
            generate_report_files(state, run_id, "Pipeline Target", "web")

        class PipelineSessionManager:
            """该测试关注流水线顺序；认证会话由独立测试覆盖。"""

            def __init__(self) -> None:
                self.lease = SessionLease()

            def ensure_session(self, target_info, profile=None, *, force_retry=False):
                validation = AuthValidationResult(
                    status=AuthValidationStatus.VALID,
                    auth_type=(profile.auth_method if profile else "username_password"),
                    message="pipeline test session ready",
                    session_established=True,
                    access_profile=profile,
                    session_lease=self.lease,
                )
                return EnsureSessionResult(validation=validation, lease=self.lease)

            def adopt_validation(self, result):
                if result.session_lease is not None:
                    self.lease = result.session_lease

            def runtime_environment(self, target_info):
                return {}

        def inconclusive_login_validation(target_info):
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type="username_password",
                message="pipeline test delegates login discovery to the model",
            )

        try:
            os.chdir(temp_dir)
            runner = AssessmentLoopRunner(
                run_id=full_state.run_id,
                target_id=full_state.target_id,
                state=full_state,
                supervisor=Supervisor(full_state),
                model_executor=full_executor,
                target_info={
                    "name": "Pipeline Target",
                    "kind": "web",
                    "locator": "http://pipeline.test",
                    "auth": {"username": "admin", "password": secret},
                },
                max_iterations=2,
                enabled_stages=list(PipelineStage),
                state_file=state_path,
                report_callback=report_callback,
                auth_validator=inconclusive_login_validation,
                session_manager=PipelineSessionManager(),
            )
            summary = runner.run()
            json_text = Path(f"report_{full_state.run_id}.json").read_text(encoding="utf-8")
            markdown_text = Path(f"report_{full_state.run_id}.md").read_text(encoding="utf-8")
        finally:
            os.chdir(original_cwd)

        expected_order = [stage.value for stage in PipelineStage]
        assert observed_order == expected_order
        assert all(
            item.status == PipelineStageStatus.COMPLETED
            for item in full_state.get_all_pipeline_stages()
        )
        assert summary["asset_discovery_complete"] is True
        assert (
            full_state.get_pipeline_stage(PipelineStage.TARGET_TYPE_DETECTION)
            .result["target_type"]
            == "web"
        )
        assert (
            full_state.get_pipeline_stage(PipelineStage.LOGIN_ENTRY_DISCOVERY)
            .result["entrypoints"][0]["path"]
            == "/login"
        )
        assert secret not in json_text
        assert secret not in markdown_text
        assert len(json.loads(json_text)["pipeline_stages"]) == 5
        assert all(stage.value in markdown_text for stage in PipelineStage)

        # 快照需要完整保留跨进程续跑所需的所有核心账本。
        restored = StateManager.load_snapshot(state_path)
        assert [item.status for item in restored.get_all_pipeline_stages()] == [
            PipelineStageStatus.COMPLETED
        ] * 5
        assert len(restored.get_all_asset_discovery()) == 13
        assert len(restored.get_all_assets()) == len(full_state.get_all_assets())
        assert len(restored.get_all_checkpoints()) == len(full_state.get_all_checkpoints())
        assert len(restored.get_all_coverage()) == len(full_state.get_all_coverage())
        assert len(restored.get_all_findings()) == len(full_state.get_all_findings())
        assert len(restored._evidence) == len(full_state._evidence)

        # JSON 配置可以只选择一个阶段，并指定续跑状态文件。
        config_path = Path(temp_dir) / "single_stage_config.json"
        config_path.write_text(json.dumps({
            "target_kind": "web",
            "target_locator": "http://pipeline.test",
            "target_name": "Pipeline Target",
            "enabled_stages": [PipelineStage.LOGIN_ENTRY_DISCOVERY.value],
            "model_executor": {"cli_tool": "claude", "model": ""},
            "state_file": state_path,
            "resume_state": True,
        }), encoding="utf-8")
        loaded_config = load_assessment_config(str(config_path))
        assert loaded_config.enabled_stages == [PipelineStage.LOGIN_ENTRY_DISCOVERY]
        assert loaded_config.model_executor.cli_tool == "claude"
        assert loaded_config.model_executor.show_progress is True
        assert loaded_config.resume_state is True
        assert loaded_config.state_file == state_path

        yaml_path = Path(temp_dir) / "unsupported.yaml"
        yaml_path.write_text("enabled_stages: []", encoding="utf-8")
        try:
            load_assessment_config(str(yaml_path))
            raise AssertionError("non-JSON config should be rejected")
        except ValueError as exc:
            assert "只支持 JSON" in str(exc)

    help_result = subprocess.run(
        [sys.executable, str(SRC_ROOT / "main.py"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--config" in help_result.stdout
    assert "--stage" not in help_result.stdout
    assert "--resume" not in help_result.stdout

    print("  [PASS] Full pipeline order, results, report, redaction and snapshot verified")
    print("  [PASS] JSON config is the only source of stage and resume controls")

    # 无覆盖项时，安全测试阶段也必须能独立结束，且不浪费模型调用。
    empty_state = StateManager("run_empty_security", "target_empty_security")
    model_called = [False]

    def should_not_run(_: LoopContext) -> AgenticLoopOutput:
        model_called[0] = True
        return AgenticLoopOutput()

    empty_runner = AssessmentLoopRunner(
        run_id=empty_state.run_id,
        target_id=empty_state.target_id,
        state=empty_state,
        supervisor=Supervisor(empty_state),
        model_executor=should_not_run,
    )
    empty_runner.run_stage(PipelineStage.SECURITY_TESTING)
    assert model_called[0] is False
    assert (
        empty_state.get_pipeline_stage(PipelineStage.SECURITY_TESTING).status
        == PipelineStageStatus.COMPLETED
    )
    print("  [PASS] Empty security stage completes independently without a model call")

    # 报告回调失败时，阶段最终状态必须从 completed 修正为 failed。
    failed_report_state = StateManager("run_failed_report", "target_failed_report")

    def failing_report_callback(_: StateManager, __: str) -> None:
        raise RuntimeError("simulated report writer failure")

    failed_report_runner = AssessmentLoopRunner(
        run_id=failed_report_state.run_id,
        target_id=failed_report_state.target_id,
        state=failed_report_state,
        supervisor=Supervisor(failed_report_state),
        model_executor=should_not_run,
        report_callback=failing_report_callback,
    )
    failed_report_runner.run_stage(PipelineStage.REPORT_GENERATION)
    failed_report_item = failed_report_state.get_pipeline_stage(
        PipelineStage.REPORT_GENERATION
    )
    assert failed_report_item.status == PipelineStageStatus.FAILED
    assert failed_report_item.completed_at is None
    assert "simulated report writer failure" in failed_report_item.notes
    print("  [PASS] Report callback failure is reflected as a failed stage")
    print("  Five-stage pipeline test PASSED!\n")

def main():
    print("\n" + "=" * 60)
    print("  Agentic Security Assessment Loop - Validation Tests")
    print("=" * 60 + "\n")

    try:
        test_core_models()
        test_state_manager()
        test_ai_asset_discovery_ledger()
        test_ai_profile_output_contract()
        test_agentic_loop()
        test_claim_vs_commit_boundary()
        test_model_executor_selection()
        test_five_stage_pipeline()

        print("=" * 60)
        print("  ALL TESTS PASSED!")
        print("=" * 60)
        return 0
    except Exception as e:
        print(f"\n[FAIL] Test failed: {e}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
