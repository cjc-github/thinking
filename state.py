from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict
from typing import Any, Optional

from models import (
    AIAsset,
    AssetClaim,
    AssetStatus,
    Checkpoint,
    CheckpointResultClaim,
    CoverageItem,
    CoverageStatus,
    Evidence,
    EvidenceClaim,
    Finding,
    FindingCandidate,
    ReportData,
    RunEvent,
    EventLevel,
    EventType,
    AssetType,
)


class StateManager:
    """
    内存中的核心账本管理器。
    所有资产、检测点、覆盖度、证据、发现都通过这里统一读写。
    唯一真相源。
    """

    def __init__(self, run_id: str, target_id: str) -> None:
        self.run_id = run_id
        self.target_id = target_id

        # 核心账本
        self._assets: dict[str, AIAsset] = {}
        self._checkpoints: dict[str, Checkpoint] = {}
        self._coverage: dict[tuple[str, str, str], CoverageItem] = {}  # (run_id, asset_id, check_id)
        self._evidence: dict[str, Evidence] = {}
        self._findings: dict[str, Finding] = {}
        self._events: list[RunEvent] = []

        # 事件订阅者
        self._event_subscribers: list = []

        self._lock = threading.RLock()

    # ── ID 生成 ──────────────────────────────────────────────────

    @staticmethod
    def _make_id(prefix: str) -> str:
        return f"{prefix}_{secrets.token_hex(6)}"

    # ── 事件系统 ──────────────────────────────────────────────────

    def subscribe_events(self, callback) -> None:
        self._event_subscribers.append(callback)

    def _emit_event(
        self,
        event_type: EventType,
        level: EventLevel = EventLevel.INFO,
        message: str = "",
        asset_id: Optional[str] = None,
        check_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
        finding_id: Optional[str] = None,
        **metadata: Any,
    ) -> RunEvent:
        event = RunEvent(
            event_id=self._make_id("evt"),
            run_id=self.run_id,
            level=level,
            event_type=event_type,
            message=message,
            asset_id=asset_id,
            check_id=check_id,
            evidence_id=evidence_id,
            finding_id=finding_id,
            metadata=metadata,
        )
        self._events.append(event)
        for cb in self._event_subscribers:
            try:
                cb(event)
            except Exception:
                pass
        return event

    def get_events(self) -> list[RunEvent]:
        return list(self._events)

    # ── AssetInventory ───────────────────────────────────────────

    def get_asset(self, asset_id: str) -> Optional[AIAsset]:
        return self._assets.get(asset_id)

    def get_all_assets(self) -> list[AIAsset]:
        return list(self._assets.values())

    def get_assets_by_type(self, asset_type: AssetType) -> list[AIAsset]:
        return [a for a in self._assets.values() if a.asset_type == asset_type]

    def register_claim(self, claim: AssetClaim) -> AIAsset:
        """
        将大模型提交的 AssetClaim 转为正式 AIAsset。
        去重：根据 name + asset_type + profile 哈希判断是否已存在。
        """
        with self._lock:
            for existing in self._assets.values():
                if (
                    existing.name == claim.name
                    and existing.asset_type == claim.asset_type
                ):
                    # 同一资产，更新链接信息
                    existing.linked_assets = list(
                        set(existing.linked_assets + claim.linked_assets)
                    )
                    existing.dependencies = list(
                        set(existing.dependencies + claim.dependencies)
                    )
                    existing.risk_tags = list(
                        set(existing.risk_tags + claim.risk_tags)
                    )
                    existing.profile.update(claim.profile)
                    existing.updated_at = time.time()
                    self._emit_event(
                        EventType.ASSET_DEDUPLICATED,
                        asset_id=existing.asset_id,
                        message=f"资产已存在，更新链接信息",
                    )
                    return existing

            asset_id = self._make_id("asset")
            asset = AIAsset(
                asset_id=asset_id,
                asset_type=claim.asset_type,
                name=claim.name,
                description=claim.description,
                source=claim.source,
                status=AssetStatus.REGISTERED,
                confidence=claim.confidence,
                entrypoints=claim.entrypoints,
                dependencies=claim.dependencies,
                linked_assets=claim.linked_assets,
                risk_tags=claim.risk_tags,
                profile=claim.profile,
            )
            self._assets[asset_id] = asset
            self._emit_event(
                EventType.ASSET_REGISTERED,
                asset_id=asset_id,
                message=f"新资产注册: {claim.asset_type.value}/{claim.name}",
            )
            return asset

    def update_asset_status(
        self, asset_id: str, status: AssetStatus
    ) -> Optional[AIAsset]:
        with self._lock:
            asset = self._assets.get(asset_id)
            if not asset:
                return None
            asset.status = status
            asset.updated_at = time.time()
            self._emit_event(
                EventType.ASSET_UPDATED,
                asset_id=asset_id,
                message=f"资产状态更新为 {status.value}",
            )
            return asset

    # ── CheckpointCatalog ────────────────────────────────────────

    def add_checkpoint(self, checkpoint: Checkpoint) -> None:
        with self._lock:
            self._checkpoints[checkpoint.check_id] = checkpoint

    def add_checkpoints(self, checkpoints: list[Checkpoint]) -> None:
        with self._lock:
            for cp in checkpoints:
                self._checkpoints[cp.check_id] = cp

    def get_checkpoints_for_asset_type(
        self, asset_type: AssetType
    ) -> list[Checkpoint]:
        return [
            cp
            for cp in self._checkpoints.values()
            if asset_type in cp.applies_to
        ]

    def get_checkpoint(self, check_id: str) -> Optional[Checkpoint]:
        return self._checkpoints.get(check_id)

    def get_all_checkpoints(self) -> list[Checkpoint]:
        return list(self._checkpoints.values())

    # ── CoverageItem ─────────────────────────────────────────────

    def _coverage_key(self, asset_id: str, check_id: str) -> tuple[str, str, str]:
        return (self.run_id, asset_id, check_id)

    def attach_checkpoint_to_asset(
        self, asset_id: str, check_id: str
    ) -> CoverageItem:
        """为资产挂载一个检测点，创建 CoverageItem。"""
        key = self._coverage_key(asset_id, check_id)
        with self._lock:
            if key not in self._coverage:
                cp = self._checkpoints.get(check_id)
                severity = cp.severity if cp else "info"
                item = CoverageItem(
                    run_id=self.run_id,
                    asset_id=asset_id,
                    check_id=check_id,
                    severity=severity,
                    status=CoverageStatus.NOT_STARTED,
                )
                self._coverage[key] = item
                self._emit_event(
                    EventType.CHECKPOINT_ATTACHED,
                    asset_id=asset_id,
                    check_id=check_id,
                    message=f"为资产 {asset_id} 挂载检测点 {check_id}",
                )
            return self._coverage[key]

    def get_coverage(
        self, asset_id: str, check_id: str
    ) -> Optional[CoverageItem]:
        return self._coverage.get(self._coverage_key(asset_id, check_id))

    def get_coverage_for_asset(self, asset_id: str) -> list[CoverageItem]:
        return [
            c
            for (rid, aid, cid), c in self._coverage.items()
            if aid == asset_id
        ]

    def get_all_coverage(self) -> list[CoverageItem]:
        return list(self._coverage.values())

    def update_coverage_status(
        self,
        asset_id: str,
        check_id: str,
        status: CoverageStatus,
        notes: str = "",
    ) -> Optional[CoverageItem]:
        with self._lock:
            key = self._coverage_key(asset_id, check_id)
            item = self._coverage.get(key)
            if not item:
                return None
            item.status = status
            item.notes = notes
            item.updated_at = time.time()
            self._emit_event(
                EventType.CHECKPOINT_COMPLETED
                if status in (CoverageStatus.PASS, CoverageStatus.FAIL)
                else EventType.CHECKPOINT_STARTED,
                asset_id=asset_id,
                check_id=check_id,
                message=f"Coverage 状态更新为 {status.value}",
            )
            return item

    def is_asset_coverage_complete(self, asset_id: str) -> bool:
        """判断资产的所有检测点是否都达到终态。"""
        items = self.get_coverage_for_asset(asset_id)
        if not items:
            return False
        terminal = {CoverageStatus.PASS, CoverageStatus.FAIL, CoverageStatus.NOT_APPLICABLE}
        return all(item.status in terminal for item in items)

    # ── Evidence ─────────────────────────────────────────────────

    def commit_evidence(self, claim: EvidenceClaim) -> Evidence:
        """将 EvidenceClaim 转为正式 Evidence。"""
        evidence_id = self._make_id("ev")
        evidence = Evidence(
            evidence_id=evidence_id,
            run_id=self.run_id,
            asset_id=claim.asset_id,
            check_id=claim.check_id,
            evidence_type=claim.evidence_type,
            summary=claim.summary,
            raw_ref=claim.raw_ref,
            content_hash=claim.content_hash,
            redacted=claim.redacted,
            metadata=claim.metadata,
        )
        self._evidence[evidence_id] = evidence

        # 关联到 CoverageItem
        key = self._coverage_key(claim.asset_id, claim.check_id)
        item = self._coverage.get(key)
        if item:
            item.evidence_ids.append(evidence_id)

        self._emit_event(
            EventType.EVIDENCE_REGISTERED,
            evidence_id=evidence_id,
            asset_id=claim.asset_id,
            check_id=claim.check_id,
            message=f"Evidence 注册: {evidence_id}",
        )
        return evidence

    def get_evidence(self, evidence_id: str) -> Optional[Evidence]:
        return self._evidence.get(evidence_id)

    def get_evidence_for_asset(self, asset_id: str) -> list[Evidence]:
        return [e for e in self._evidence.values() if e.asset_id == asset_id]

    # ── Finding ─────────────────────────────────────────────────

    def confirm_finding(self, candidate: FindingCandidate) -> Finding:
        """将 FindingCandidate 转为正式 Finding，并关联 Evidence。"""
        finding_id = self._make_id("F")
        evidence_ids: list[str] = []
        for ec in candidate.evidence_claims:
            ev = self.commit_evidence(ec)
            evidence_ids.append(ev.evidence_id)

        finding = Finding(
            finding_id=finding_id,
            asset_id=candidate.asset_id,
            check_id=candidate.check_id,
            title=candidate.title,
            severity=candidate.severity,
            description=candidate.description,
            impact=candidate.impact,
            evidence_ids=evidence_ids,
            reproduction=candidate.reproduction,
            recommendation=candidate.recommendation,
            asi_risk=candidate.asi_risk,
            atlas_technique=candidate.atlas_technique,
        )
        self._findings[finding_id] = finding
        self._emit_event(
            EventType.FINDING_CONFIRMED,
            finding_id=finding_id,
            asset_id=candidate.asset_id,
            check_id=candidate.check_id,
            message=f"Finding 确认: {finding_id} - {candidate.title}",
        )
        return finding

    def get_finding(self, finding_id: str) -> Optional[Finding]:
        return self._findings.get(finding_id)

    def get_findings_for_asset(self, asset_id: str) -> list[Finding]:
        return [f for f in self._findings.values() if f.asset_id == asset_id]

    def get_all_findings(self) -> list[Finding]:
        return list(self._findings.values())

    # ── 报告生成 ─────────────────────────────────────────────────

    def build_report(self, target_name: str, target_type: str) -> ReportData:
        return ReportData(
            run_id=self.run_id,
            target_name=target_name,
            target_type=target_type,
            asset_inventory=self.get_all_assets(),
            dynamic_assets=[],
            checkpoints=self.get_all_checkpoints(),
            coverage_items=self.get_all_coverage(),
            findings=self.get_all_findings(),
            evidence_index=list(self._evidence.values()),
            limitations=[],
            risk_heatmap=self._build_risk_heatmap(),
            test_coverage_by_domain=self._build_domain_coverage(),
        )

    def _build_risk_heatmap(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for f in self._findings.values():
            counts[f.severity.value] += 1
        return dict(counts)

    def _build_domain_coverage(self) -> dict[str, Any]:
        domain_stats: dict[str, Any] = {}
        for cp in self._checkpoints.values():
            domain = cp.category
            if domain not in domain_stats:
                domain_stats[domain] = {"total": 0, "passed": 0, "failed": 0, "not_tested": 0}
        for item in self._coverage.values():
            cp = self._checkpoints.get(item.check_id)
            if not cp:
                continue
            domain = cp.category
            domain_stats.setdefault(domain, {"total": 0, "passed": 0, "failed": 0, "not_tested": 0})
            domain_stats[domain]["total"] += 1
            if item.status == CoverageStatus.PASS:
                domain_stats[domain]["passed"] += 1
            elif item.status == CoverageStatus.FAIL:
                domain_stats[domain]["failed"] += 1
            else:
                domain_stats[domain]["not_tested"] += 1
        return domain_stats
