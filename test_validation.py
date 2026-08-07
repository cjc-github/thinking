#!/usr/bin/env python3
"""
快速验证脚本：测试核心账本和 Agentic Loop 是否正常工作。
"""

import json
import secrets
import sys
import traceback

from models import (
    AssetType,
    AssetClaim,
    Checkpoint,
    CoverageStatus,
    EvidenceType,
    FindingCandidate,
    Severity,
)
from schemas import AgenticLoopOutput, LoopContext
from state import StateManager
from loop_runner import AssessmentLoopRunner, Supervisor


def test_core_models():
    """测试核心数据模型。"""
    print("=" * 60)
    print("TEST 1: Core Data Models")
    print("=" * 60)

    from models import AIAsset, AssetStatus, Evidence, Finding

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
    from models import EvidenceClaim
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


def test_agentic_loop():
    """测试完整的 Agentic Loop 闭环。"""
    print("=" * 60)
    print("TEST 3: Agentic Security Assessment Loop")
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

    # 模拟模型执行器
    call_count = [0]

    def mock_executor(context: LoopContext) -> AgenticLoopOutput:
        call_count[0] += 1

        # 第 1 轮：测试 Agent，发现 MCP
        if call_count[0] == 1:
            return AgenticLoopOutput(
                new_asset_claims=[{
                    "asset_type": AssetType.MCP.value,
                    "name": "discovered-mcp",
                    "description": "A dynamically discovered MCP",
                }],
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
                limitations=[],
                next_actions=["Test discovered MCP"],
            )

        # 第 2 轮：测试 MCP
        elif call_count[0] == 2:
            # 获取刚刚发现的 MCP asset_id
            mcp_assets = state.get_assets_by_type(AssetType.MCP)
            mcp_id = mcp_assets[0].asset_id if mcp_assets else "unknown"

            return AgenticLoopOutput(
                new_asset_claims=[],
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
                limitations=[],
                next_actions=["All tests complete"],
            )

        # 第 3+ 轮：其余完成
        else:
            results = []
            for pc in context.pending_checkpoints:
                results.append({
                    "asset_id": pc["asset_id"],
                    "check_id": pc["check_id"],
                    "status": CoverageStatus.PASS.value,
                    "notes": "Test passed",
                })
            return AgenticLoopOutput(
                checkpoint_results=results,
                next_actions=["Done"],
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
    assert call_count[0] >= 2
    print(f"  [PASS] Loop completed in {call_count[0]} iterations")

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
    print("  [PASS] Report data generated correctly")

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
    print("TEST 4: Claim vs Commit Boundary")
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
    context = LoopContext(run_id=run_id, iteration=1, target_info={})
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


def main():
    print("\n" + "=" * 60)
    print("  Agentic Security Assessment Loop - Validation Tests")
    print("=" * 60 + "\n")

    try:
        test_core_models()
        test_state_manager()
        test_agentic_loop()
        test_claim_vs_commit_boundary()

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
