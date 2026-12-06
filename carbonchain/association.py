"""协会发布簿：把训练航程的纸面碳披露实际记进对应的季度披露账户。

建在原 source 归集站/出证方之上，业务主体是"协会"而不是机场。

核心不变量
----------
1. **一段公里区间只在一本账里归属一次。** 计算本次"可入账区间"时，从申请
   区间里扣掉三样东西：本账户已锁区间、他账户已归属区间、他账户待补占位。
   于是"已锁部分"不会被新声明跟着重复上册；本地章也不会把他台段并入。
2. **单一负责人证明。** 联合账：本次自有公里 + 他账户已归属公里必须恰好铺满
   申请区间（`both-sides-proven`），共认区间只由一本账负责。本地账：申请段
   必须全部落在本站申报人的覆盖内、且不含任何他账户公里（`local-parts-only`）。
3. **期界 / 法区 / 订阅 / 印章先行。** 签发日须落在机场已登记报表期；每段
   证明材料的生效时间域须落在本季且不晚于签发日；机场须在对应法区该季
   通过区域资格审查；公开订阅范围须覆盖该段。
4. **旧季整体冻结。** 已印上年鉴的旧季账户整体锁定，声明保留原有效版本、
   账户与里程；新季新授权不能补改旧季，旧季账户拒收任何新声明。
5. **换版续签只动未归属部分。** 印章 / 订阅范围 / 区域资格三个维度各自独立
   换版；已签声明的原版本与原里程不被覆盖，新段按新版本链 `supersedes`
   续签。
6. **实际受理可回查。** 每次受理/签出/核对都落决策日志；订阅者可凭
   声明号 / 待补号 / 账户号回查，不依赖运营手工抄表。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .authority import Certifier, Deferral, Issuance, ReportingPeriod

# ---------------------------------------------------------------- 账别
LEDGER_COMBINED = "combined"   # 联合账户：共认区间单一负责人上账
LEDGER_LOCAL = "local"         # 本地账户：本站声明不得并入他台待补段

# ---------------------------------------------------------------- 结论
RESOLVED = "resolved"
PENDING = "pending"
DEFERRED = "deferred"
NO_NEW_KM = "no-new-km"

# 证明结论
BOTH_SIDES_PROVEN = "both-sides-proven"
LOCAL_PARTS_ONLY = "local-parts-only"
SEGMENT_UNPROVEN = "segment-unproven"
APPEARS_ALREADY_ATTRIBUTED = "appears-already-attributed"

# 拒收原因
STAMP_NOT_VALID = "stamp-not-valid"
STAMP_ALREADY_RETIRED = "stamp-already-retired"
SUBSCRIPTION_OUT_OF_THESE_RANGES = "subscription-out-of-these-ranges"
AIRPORT_NOT_QUALIFIED_IN_PERIOD = "airport-not-qualified-in-period"
PERIOD_MISMATCH = "period-mismatch"
RANGE_TIME_DOMAIN_OUT_OF_PERIOD = "range-time-domain-out-of-period"
RANGE_IN_TIME_NOT_SIGNED = "range-in-time-not-signed"
LOCAL_OVERLAPS_ATTRIBUTED = "local-overlaps-attributed"
SOURCE_NOT_PROVEN = "source-report-not-proven"
CERTIFIER_DEFERRED = "certifier-deferred"
ACCOUNT_FROZEN = "account-frozen-old-season"
AWAITING_SEGMENT = "awaiting-segment-material"
EXPECTED_KM_MISMATCH = "expected-km-mismatch"
OTHER_SEGMENT_PENDING = "other-segment-still-pending"


# ---------------------------------------------------------------- 账/章/订阅
@dataclass(frozen=True, slots=True)
class LedgerAccount:
    account_id: str
    airport_id: str
    kind: str                       # combined | local
    jurisdiction: str
    period_id: str
    period_dates: tuple[str, str]
    scope_km: tuple[int, int]
    region: str
    stamp_id: str
    subscription_id: str
    season: str = ""                # 旧季标签；空 = 在开季
    locked: bool = False            # 已印年鉴的旧季整体冻结


@dataclass(frozen=True, slots=True)
class Stamp:
    stamp_id: str
    airport_id: str
    valid_from: str
    valid_to: str | None
    retired_at: str | None = None

    def valid_on(self, on_day: str) -> bool:
        if self.retired_at is not None and self.retired_at <= on_day:
            return False
        return (self.valid_from <= on_day
                and (self.valid_to is None or on_day < self.valid_to))


@dataclass(frozen=True, slots=True)
class Subscription:
    subscription_id: str
    airport_id: str
    scope_km: tuple[int, int]
    valid_from: str
    valid_to: str | None

    def valid_on(self, on_day: str) -> bool:
        return (self.valid_from <= on_day
                and (self.valid_to is None or on_day < self.valid_to))

    def covers(self, span: tuple[int, int]) -> bool:
        return self.scope_km[0] <= span[0] and span[1] <= self.scope_km[1]


@dataclass(frozen=True, slots=True)
class Qualification:
    airport_id: str
    jurisdiction: str
    period_id: str
    region: str
    valid_from: str
    valid_to: str

    def valid_on(self, on_day: str) -> bool:
        return self.valid_from <= on_day < self.valid_to


# ---------------------------------------------------------------- 证据/声明
@dataclass(frozen=True, slots=True)
class DedupProof:
    segment: str
    claim_start_km: int
    claim_end_km: int
    claim_length_km: int
    own_responsible_km: int
    other_side_signed_km: int
    already_locked_km: int
    counted_total_km: int
    shared_ranges: tuple[tuple[int, int], ...]
    single_responsible: bool
    resolution: str


@dataclass(frozen=True, slots=True)
class AttributedPiece:
    piece_id: str
    reporter: str
    start_km: int
    end_km: int
    order_no: str


@dataclass(frozen=True, slots=True)
class Declaration:
    declaration_id: str
    account_id: str
    airport_id: str
    kind: str
    jurisdiction: str
    period_id: str
    season: str
    flight: str
    family: str
    version: int
    supersedes_declaration: str | None
    stamp_id: str
    signed_date: str
    source_report_id: str
    source_family: str
    source_mode: str
    source_as_of: str
    net_km: int                     # 本次新归属的公里（不重复上册）
    covered_range: tuple[int, int]
    union_net_km: int               # 来源并集净里程（用于证明）
    witness_refs: tuple[str, ...]
    status: str
    reason: str | None
    proof: DedupProof | None
    per_piece: tuple[AttributedPiece, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        out = asdict(self)
        out["proof"] = asdict(self.proof) if self.proof else None
        out["per_piece"] = [asdict(p) for p in self.per_piece]
        out["covered_range"] = list(self.covered_range)
        return out

    @classmethod
    def from_dict(cls, raw: dict) -> "Declaration":
        proof = raw.get("proof")
        return cls(
            **{k: v for k, v in raw.items()
               if k not in ("proof", "per_piece", "covered_range")},
            covered_range=tuple(raw["covered_range"]),
            proof=DedupProof(**proof) if proof else None,
            per_piece=tuple(AttributedPiece(**p)
                            for p in raw.get("per_piece", [])))


@dataclass(frozen=True, slots=True)
class ClaimRange:
    start_km: int
    end_km: int
    signature_from: str
    signature_to: str


@dataclass
class RegistrationRequest:
    airport_id: str
    account_kind: str
    period_id: str
    jurisdiction: str
    signed_date: str
    flight: str
    mode: str
    claims: tuple[ClaimRange, ...]
    expected_net_km: int                   # 申请人预期本次"新增"归属公里
    source_report_ref: str | None = None   # 引用已有报告回查取材
    local_reporter: str | None = None      # 本地账：仅本站申报人可并入
    expected_other_signed_km: int = 0      # 显式声明他侧已归属（联合证明用）
    pending_range: tuple[int, int] | None = None   # 本申请受理后为另一段留待补占位
    stamp_id: str | None = None            # 覆盖账户绑定印章（换版场景）
    subscription_id: str | None = None     # 覆盖账户绑定订阅（换版场景）
    witnesses: list | None = None
    note: str = ""

    def claim_union(self) -> tuple[int, int]:
        return (min(c.start_km for c in self.claims),
                max(c.end_km for c in self.claims))


# ---------------------------------------------------------------- 区间工具
def merge_ranges(ranges) -> list[tuple[int, int]]:
    if not ranges:
        return []
    ordered = sorted(tuple(r) for r in ranges)
    out = [list(ordered[0])]
    for lo, hi in ordered[1:]:
        if lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(lo, hi) for lo, hi in out]


def subtract_ranges(base, cuts) -> list[tuple[int, int]]:
    result = merge_ranges(base)
    for clo, chi in merge_ranges(cuts):
        nxt: list[tuple[int, int]] = []
        for lo, hi in result:
            if chi <= lo or hi <= clo:
                nxt.append((lo, hi))
                continue
            if lo < clo:
                nxt.append((lo, clo))
            if chi < hi:
                nxt.append((chi, hi))
        result = nxt
    return merge_ranges(result)


def intersect_ranges(a, b) -> list[tuple[int, int]]:
    out = []
    for alo, ahi in merge_ranges(a):
        for blo, bhi in merge_ranges(b):
            lo, hi = max(alo, blo), min(ahi, bhi)
            if hi > lo:
                out.append((lo, hi))
    return merge_ranges(out)


def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def total_len(ranges) -> int:
    return sum(hi - lo for lo, hi in merge_ranges(ranges))


# ---------------------------------------------------------------- 发布簿
class AssociationLedger:
    def __init__(self, store_dir: str, accounts: list[LedgerAccount],
                 stamps: list[Stamp], subscriptions: list[Subscription],
                 qualifiers: list[Qualification],
                 periods: dict[str, ReportingPeriod]):
        self.store_dir = store_dir
        self.accounts = {a.account_id: a for a in accounts}
        self.stamps = {s.stamp_id: s for s in stamps}
        self.subscriptions = {s.subscription_id: s for s in subscriptions}
        self.qualifiers = list(qualifiers)
        self.periods = dict(periods)
        self.declarations: list[Declaration] = []
        self.pending: dict[str, Declaration] = {}
        self.seq = 0
        for sub in ("declarations", "pending", "ledger"):
            os.makedirs(os.path.join(store_dir, sub), exist_ok=True)
        self._load_existing()
        for acct in self.accounts.values():
            self._refresh_balance(acct.account_id)

    # ------------------------------------------------------------ 持久化
    def _load_existing(self) -> None:
        for name in sorted(os.listdir(os.path.join(self.store_dir,
                                                   "declarations"))):
            if name.endswith(".json"):
                with open(os.path.join(self.store_dir, "declarations", name),
                          encoding="utf-8") as fh:
                    self.declarations.append(
                        Declaration.from_dict(json.load(fh)))
        for name in sorted(os.listdir(os.path.join(self.store_dir, "pending"))):
            if name.endswith(".json"):
                with open(os.path.join(self.store_dir, "pending", name),
                          encoding="utf-8") as fh:
                    decl = Declaration.from_dict(json.load(fh))
                self.pending[decl.account_id] = decl
        self.seq = max(
            [int(d.declaration_id.split("-")[1])
             for d in self.declarations + list(self.pending.values())] or [0])

    def _next_decl_id(self) -> str:
        self.seq += 1
        return f"DCL-{self.seq:04d}"

    def _persist(self, decl: Declaration) -> None:
        sub = "pending" if decl.status == PENDING else "declarations"
        path = os.path.join(self.store_dir, sub, f"{decl.declaration_id}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(decl.to_dict(), fh, ensure_ascii=False, indent=2)
        self._refresh_balance(decl.account_id)
        self._log({"action": "reserve" if decl.status == PENDING else "sign",
                   "declaration_id": decl.declaration_id,
                   "account_id": decl.account_id, "kind": decl.kind,
                   "status": decl.status, "reason": decl.reason,
                   "net_km": decl.net_km,
                   "covered_range": list(decl.covered_range),
                   "signed_date": decl.signed_date})

    def _log(self, entry: dict) -> None:
        entry = {"at": datetime.now().isoformat(timespec="seconds"), **entry}
        with open(os.path.join(self.store_dir, "decisions.jsonl"),
                  "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def balance_path(self, account_id: str) -> str:
        return os.path.join(self.store_dir, "ledger", f"{account_id}.json")

    def _refresh_balance(self, account_id: str) -> None:
        acct = self.accounts[account_id]
        attributed = sum(d.net_km for d in self.declarations
                         if d.account_id == account_id and d.status == RESOLVED)
        pend = self.pending.get(account_id)
        pending_gap = (pend.covered_range[1] - pend.covered_range[0]
                       if pend else 0)
        capacity = acct.scope_km[1] - acct.scope_km[0]
        locked = [list(d.covered_range) for d in self.declarations
                  if d.account_id == account_id and d.status == RESOLVED
                  and d.net_km > 0]
        # 待补占位与已归属在本账户内不应交叠：余额不得为负
        gap = total_len(subtract_ranges(
            [(acct.scope_km[0], acct.scope_km[1])],
            [r for r in locked]))
        remaining = capacity - attributed
        payload = {
            "account_id": account_id, "airport_id": acct.airport_id,
            "kind": acct.kind, "jurisdiction": acct.jurisdiction,
            "period_id": acct.period_id,
            "period_dates": list(acct.period_dates),
            "scope_km": list(acct.scope_km), "region": acct.region,
            "season": acct.season, "frozen": acct.locked,
            "attributed_net_km": attributed, "pending_gap_km": pending_gap,
            "capacity_km": capacity,
            "remaining_km": max(remaining, 0),
            "uncovered_km": gap,
            "locked_ranges": locked,
            "pending_range": (list(pend.covered_range) if pend else None),
        }
        with open(self.balance_path(account_id), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ 账户定位
    def account(self, airport_id: str, kind: str,
                period_id: str) -> LedgerAccount | None:
        for acct in self.accounts.values():
            if (acct.airport_id == airport_id and acct.kind == kind
                    and acct.period_id == period_id):
                return acct
        return None

    def open_account(self, airport_id: str, kind: str,
                     period_id: str) -> LedgerAccount | None:
        acct = self.account(airport_id, kind, period_id)
        return acct if acct is not None and not acct.locked else None

    def _resolved_same(self, account_id: str) -> list[tuple[int, int]]:
        return [(d.covered_range[0], d.covered_range[1])
                for d in self.declarations
                if d.account_id == account_id and d.status == RESOLVED
                and d.net_km > 0]

    def _resolved_other(self, account_id: str, period_id: str,
                        flight: str) -> list[tuple[int, int, str]]:
        """他账户已归属区间，只与本季本航班相关（跨季/跨航班不占位）。"""
        return [(*d.covered_range, d.account_id)
                for d in self.declarations
                if d.account_id != account_id and d.status == RESOLVED
                and d.net_km > 0 and d.period_id == period_id
                and d.flight == flight]

    def _pending_other(self, account_id: str, period_id: str,
                       flight: str) -> list[tuple[int, int, str]]:
        return [(d.covered_range[0], d.covered_range[1], aid)
                for aid, d in self.pending.items()
                if aid != account_id and d.period_id == period_id
                and d.flight == flight]

    # ------------------------------------------------------------ 门控
    def _check_gates(self, req: RegistrationRequest, acct: LedgerAccount,
                     stamp: Stamp, sub: Subscription,
                     period: ReportingPeriod) -> str | None:
        if stamp.airport_id != req.airport_id:
            return STAMP_NOT_VALID
        if stamp.retired_at is not None and stamp.retired_at <= req.signed_date:
            return STAMP_ALREADY_RETIRED
        if not stamp.valid_on(req.signed_date):
            return STAMP_NOT_VALID
        if not sub.valid_on(req.signed_date):
            return SUBSCRIPTION_OUT_OF_THESE_RANGES
        if not (period.start <= req.signed_date <= period.end):
            return PERIOD_MISMATCH
        if self._qualification(req.airport_id, acct.jurisdiction, acct.region,
                               req.period_id, req.signed_date) is None:
            return AIRPORT_NOT_QUALIFIED_IN_PERIOD
        for claim in req.claims:
            if not sub.covers((claim.start_km, claim.end_km)):
                return SUBSCRIPTION_OUT_OF_THESE_RANGES
            if not (period.start <= claim.signature_from
                    and claim.signature_to <= period.end):
                return RANGE_TIME_DOMAIN_OUT_OF_PERIOD
            if claim.signature_to > req.signed_date:
                return RANGE_IN_TIME_NOT_SIGNED
            if claim.end_km <= claim.start_km:
                return SEGMENT_UNPROVEN
        return None

    def _qualification(self, airport_id: str, jurisdiction: str, region: str,
                       period_id: str, on_day: str) -> Qualification | None:
        for q in self.qualifiers:
            if (q.airport_id == airport_id and q.jurisdiction == jurisdiction
                    and q.region == region
                    and q.period_id == period_id and q.valid_on(on_day)):
                return q
        return None

    # ------------------------------------------------------------ 主受理
    def register(self, req: RegistrationRequest,
                 certifier: Certifier | None = None) -> Declaration:
        """协会实际受理并签出一张声明，或留痕一条拒收结论。"""
        acct = self.open_account(req.airport_id, req.account_kind,
                                 req.period_id)
        if acct is None:
            frozen = self.account(req.airport_id, req.account_kind,
                                  req.period_id)
            if frozen is not None and frozen.locked:
                return self._defer(req, frozen, ACCOUNT_FROZEN)
            raise KeyError(
                f"{req.airport_id} 未开 {req.account_kind}/{req.period_id} 账")
        stamp = self.stamps.get(req.stamp_id or acct.stamp_id)
        sub = self.subscriptions.get(
            req.subscription_id or acct.subscription_id)
        period = self.periods.get(req.period_id)
        if stamp is None or sub is None or period is None:
            raise KeyError("账户绑定的印章/订阅/期界未登记")
        gate = self._check_gates(req, acct, stamp, sub, period)
        if gate:
            return self._defer(req, acct, gate)

        if certifier is None:
            certifier = Certifier(self.store_dir)
        report, reason = self._source_report(req, certifier)
        if reason:
            return self._defer(req, acct, reason)
        if report.flight != req.flight:
            return self._defer(req, acct, SOURCE_NOT_PROVEN)

        claimed = merge_ranges([(c.start_km, c.end_km) for c in req.claims])
        scope_reason = self._scope_check(req, acct, certifier, report, claimed)
        if scope_reason:
            return self._defer(req, acct, scope_reason)

        same_locked = self._resolved_same(acct.account_id)
        other_owned = self._resolved_other(acct.account_id, req.period_id,
                                           req.flight)
        other_pending = self._pending_other(acct.account_id, req.period_id,
                                            req.flight)
        own_pending = self.pending.get(acct.account_id)

        # 本地章：碰到任何他账户已归属 / 待补段即为并入了对方
        if acct.kind == LEDGER_LOCAL:
            foreign = [(lo, hi) for lo, hi, _a in other_owned + other_pending]
            if intersect_ranges(claimed, foreign):
                return self._defer(req, acct, LOCAL_OVERLAPS_ATTRIBUTED)
            if req.expected_other_signed_km != 0:
                return self._defer(req, acct, LOCAL_OVERLAPS_ATTRIBUTED)

        # 联合章可受理他账户待补段：只要本次能证明整段单一负责人，
        # 就由本账户把这整段归属掉，并让其待补占位失效。
        absorbable_pending = []
        if acct.kind == LEDGER_COMBINED:
            absorbable_pending = [
                (lo, hi) for lo, hi, _a in other_pending
                if intersect_ranges(claimed, [(lo, hi)])]

        cuts = list(same_locked)
        cuts += [(lo, hi) for lo, hi, _a in other_owned]
        bookable = subtract_ranges(claimed, cuts)
        # 待补段只有在本申请完整覆盖它时才会被吞并；仅部分重叠 -> 仍暂候
        if absorbable_pending and not self._covers_absorbed(
                claimed, absorbable_pending):
            return self._defer(req, acct, OTHER_SEGMENT_PENDING)
        absorbed_accounts = [
            a for lo, hi, a in other_pending
            if intersect_ranges(claimed, [(lo, hi)])] \
            if absorbable_pending else []

        if not bookable:
            proof = self._proof(req, acct, report, claimed, [], other_owned,
                                same_locked)
            decl = self._make_decl(req, acct, report, NO_NEW_KM,
                                   net=0, covered=(0, 0),
                                   reason=APPEARS_ALREADY_ATTRIBUTED,
                                   proof=proof)
            self._consume_pending(acct)
            return decl

        own = total_len(bookable)
        already = total_len(intersect_ranges(
            claimed, [(lo, hi) for lo, hi, _a in other_owned]))
        locked_ov = total_len(intersect_ranges(claimed, same_locked))
        proof = self._proof(req, acct, report, claimed, bookable,
                            other_owned, same_locked)

        if acct.kind == LEDGER_COMBINED:
            if own + already + locked_ov != total_len(claimed):
                return self._defer(req, acct, SEGMENT_UNPROVEN)
            # 申请人显式声明他侧已归属时，必须与本账算出的他侧一致；
            # 不显式声明（0）视为由本账自动核对。
            if req.expected_other_signed_km and \
                    req.expected_other_signed_km != already:
                return self._defer(req, acct, SEGMENT_UNPROVEN)
        if own != req.expected_net_km:
            return self._defer(req, acct, EXPECTED_KM_MISMATCH)

        covered = (bookable[0][0], bookable[-1][1])
        decl = self._make_decl(req, acct, report, RESOLVED, net=own,
                               covered=covered, reason=None, proof=proof)
        self._consume_pending(acct)
        for aid in absorbed_accounts:
            self._drop_pending(aid)
        if req.pending_range is not None:
            self.reserve(airport_id=acct.airport_id, kind=acct.kind,
                         period_id=req.period_id, flight=req.flight,
                         span=req.pending_range, signed_date=req.signed_date,
                         source_report_ref=report.report_id,
                         mode=req.mode)
        return decl

    def _covers_absorbed(self, claimed, pending_spans) -> bool:
        """申请区间必须完整覆盖待补段，才允许由本联合账吞并它。"""
        return not subtract_ranges(pending_spans, claimed)

    def _drop_pending(self, account_id: str) -> None:
        stale = self.pending.pop(account_id, None)
        if stale is not None:
            try:
                os.remove(os.path.join(self.store_dir, "pending",
                                       f"{stale.declaration_id}.json"))
            except FileNotFoundError:
                pass
            self._refresh_balance(account_id)

    def seal_pending(self, req: RegistrationRequest,
                     certifier: Certifier | None = None) -> Declaration:
        """另一段材料齐备后依法续签：只补尚未归属的差额，旧声明不动。"""
        return self.register(req, certifier)

    def _scope_check(self, req: RegistrationRequest, acct: LedgerAccount,
                     certifier: Certifier, report: Issuance,
                     claimed) -> str | None:
        lo, hi = report.covered_range
        if acct.kind == LEDGER_COMBINED:
            if not (lo <= claimed[0][0] and claimed[-1][1] <= hi):
                return SEGMENT_UNPROVEN
            return None
        # 本地账：申请段必须全部落在本站申报人的覆盖内
        if not req.local_reporter:
            return LOCAL_OVERLAPS_ATTRIBUTED
        cov = self._local_coverage(certifier, req.flight,
                                   report.issue_date, req.local_reporter)
        if subtract_ranges(claimed, cov):
            return LOCAL_OVERLAPS_ATTRIBUTED
        return None

    def _local_coverage(self, certifier: Certifier, flight: str,
                        as_of: str, reporter: str) -> list[tuple[int, int]]:
        pieces = [p for p in certifier.blocks.active_pieces(flight, as_of)
                  if p.reporter == reporter]
        return merge_ranges([(p.start_km, p.end_km) for p in pieces])

    # ------------------------------------------------------------ 证明
    def _proof(self, req: RegistrationRequest, acct: LedgerAccount,
               report: Issuance, claimed, bookable, other_owned,
               same_locked) -> DedupProof:
        shared = merge_ranges([
            (d["start_km"], d["end_km"])
            for d in report.station_detail.get("disputes", [])])
        claim_len = total_len(claimed)
        already = total_len(intersect_ranges(
            claimed, [(lo, hi) for lo, hi, _a in other_owned]))
        locked_ov = total_len(intersect_ranges(claimed, same_locked))
        own = total_len(bookable)
        if acct.kind == LEDGER_COMBINED:
            single = own + already + locked_ov == claim_len
            resolution = BOTH_SIDES_PROVEN if single else SEGMENT_UNPROVEN
        else:
            single = already == 0 and locked_ov == 0 and own == claim_len
            resolution = LOCAL_PARTS_ONLY if single else LOCAL_OVERLAPS_ATTRIBUTED
        sources = report.station_detail.get("segments", [])
        segment_name = sources[0]["segment"] if sources else ""
        return DedupProof(
            segment=segment_name, claim_start_km=claimed[0][0],
            claim_end_km=claimed[-1][1], claim_length_km=claim_len,
            own_responsible_km=own, other_side_signed_km=already,
            already_locked_km=locked_ov,
            counted_total_km=own + already + locked_ov,
            shared_ranges=tuple(shared), single_responsible=single,
            resolution=resolution)

    def _make_decl(self, req: RegistrationRequest, acct: LedgerAccount,
                   report: Issuance, status: str, *, net: int,
                   covered: tuple[int, int], reason: str | None,
                   proof: DedupProof | None) -> Declaration:
        family = self._family_for(acct.account_id, req.period_id, req.flight)
        prior = self._latest(acct.account_id, family)
        decl = Declaration(
            declaration_id=self._next_decl_id(), account_id=acct.account_id,
            airport_id=acct.airport_id, kind=acct.kind,
            jurisdiction=acct.jurisdiction, period_id=req.period_id,
            season=acct.season, flight=req.flight, family=family,
            version=(prior.version + 1 if prior else 1),
            supersedes_declaration=prior.declaration_id if prior else None,
            stamp_id=req.stamp_id or acct.stamp_id, signed_date=req.signed_date,
            source_report_id=report.report_id, source_family=report.family,
            source_mode=report.mode, source_as_of=report.issue_date,
            net_km=net, covered_range=covered, union_net_km=report.net_km,
            witness_refs=report.witness_refs, status=status, reason=reason,
            proof=proof, per_piece=self._per_piece(report))
        self.declarations.append(decl)
        self._persist(decl)
        return decl

    def _defer(self, req: RegistrationRequest, acct: LedgerAccount,
               reason: str) -> Declaration:
        family = self._family_for(acct.account_id, req.period_id, req.flight)
        decl = Declaration(
            declaration_id=self._next_decl_id(), account_id=acct.account_id,
            airport_id=acct.airport_id, kind=acct.kind,
            jurisdiction=acct.jurisdiction, period_id=req.period_id,
            season=acct.season, flight=req.flight, family=family, version=0,
            supersedes_declaration=None, stamp_id=req.stamp_id or acct.stamp_id,
            signed_date=req.signed_date, source_report_id="",
            source_family="", source_mode=req.mode, source_as_of="",
            net_km=0, covered_range=(0, 0), union_net_km=0,
            witness_refs=(), status=DEFERRED, reason=reason,
            proof=None, per_piece=())
        self.declarations.append(decl)
        self._persist(decl)
        return decl

    def _consume_pending(self, acct: LedgerAccount) -> None:
        stale = self.pending.pop(acct.account_id, None)
        if stale is not None:
            try:
                os.remove(os.path.join(self.store_dir, "pending",
                                       f"{stale.declaration_id}.json"))
            except FileNotFoundError:
                pass
            self._refresh_balance(acct.account_id)

    # ------------------------------------------------------------ 待补占位
    def reserve(self, *, airport_id: str, kind: str, period_id: str,
                flight: str, span: tuple[int, int], signed_date: str,
                source_report_ref: str, mode: str = "trustee",
                note: str = "awaiting segment material") -> Declaration:
        """为尚未齐备的另一段留一个待补占位（net=0，不计归属）。"""
        acct = self.account(airport_id, kind, period_id)
        if acct is None or acct.locked:
            raise KeyError("账户不可用，不能留待补占位")
        if span[1] <= span[0]:
            raise ValueError("待补段里程表尾须大于表头")
        if not (acct.scope_km[0] <= span[0] and span[1] <= acct.scope_km[1]):
            raise ValueError("待补段超出账户公开订阅范围")
        report = self._read_report(source_report_ref)
        family = self._family_for(acct.account_id, period_id, flight)
        prior = self._latest(acct.account_id, family)
        decl = Declaration(
            declaration_id=self._next_decl_id(), account_id=acct.account_id,
            airport_id=acct.airport_id, kind=acct.kind,
            jurisdiction=acct.jurisdiction, period_id=period_id,
            season=acct.season, flight=flight, family=family,
            version=(prior.version + 1 if prior else 1),
            supersedes_declaration=prior.declaration_id if prior else None,
            stamp_id=acct.stamp_id, signed_date=signed_date,
            source_report_id=report.report_id, source_family=report.family,
            source_mode=mode, source_as_of=report.issue_date,
            net_km=0, covered_range=span, union_net_km=report.net_km,
            witness_refs=report.witness_refs, status=PENDING,
            reason=AWAITING_SEGMENT, proof=None,
            per_piece=self._per_piece(report))
        self.pending[acct.account_id] = decl
        self._persist(decl)
        return decl

    # ------------------------------------------------------------ 核对
    def probe(self, airport_id: str, kind: str, period_id: str,
              span: tuple[int, int], flight: str | None = None) -> dict:
        """另递一份好申请：只核对是否已被上一声明或待补段占位，不上账。

        占位核对只在本季本航班内进行；旧季已签页不计入本季占位。
        """
        acct = self.open_account(airport_id, kind, period_id)
        if acct is None:
            raise KeyError(f"{airport_id} 未开 {kind}/{period_id} 账")
        owners = []
        for d in self.declarations:
            if d.status == RESOLVED and d.net_km > 0 \
                    and d.period_id == period_id \
                    and (flight is None or d.flight == flight) \
                    and overlaps(span, d.covered_range):
                owners.append({"declaration_id": d.declaration_id,
                               "account_id": d.account_id, "kind": d.kind,
                               "range": list(d.covered_range),
                               "state": "signed"})
        for d in self.pending.values():
            if d.period_id == period_id \
                    and (flight is None or d.flight == flight) \
                    and overlaps(span, d.covered_range):
                owners.append({"declaration_id": d.declaration_id,
                               "account_id": d.account_id, "kind": d.kind,
                               "range": list(d.covered_range),
                               "state": "pending"})
        status = APPEARS_ALREADY_ATTRIBUTED if owners else SEGMENT_UNPROVEN
        self._log({"action": "probe", "airport_id": airport_id,
                   "kind": kind, "period_id": period_id,
                   "span": list(span), "status": status,
                   "occupied_by": [o["declaration_id"] for o in owners]})
        return {"kind": kind, "account_id": acct.account_id,
                "range_km": list(span), "status": status,
                "occupied_by": owners, "re_kilometres": 0}

    # ------------------------------------------------------------ 回查
    def query(self, ref: str) -> dict:
        for sub, view in (("declarations", "declaration"),
                          ("pending", "pending-declaration")):
            path = os.path.join(self.store_dir, sub, f"{ref}.json")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    return {"view": view, **json.load(fh)}
        if ref in self.accounts:
            return {"view": "ledger-account", **self._balance(ref)}
        raise KeyError(f"编号 {ref} 不存在")

    def _balance(self, account_id: str) -> dict:
        path = self.balance_path(account_id)
        if not os.path.exists(path):
            self._refresh_balance(account_id)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def historical_view(self, decl_id: str) -> dict:
        for d in self.declarations + list(self.pending.values()):
            if d.declaration_id == decl_id:
                return d.to_dict()
        raise KeyError(decl_id)

    def seed_historical(self, *, account_id: str, flight: str,
                        source_report_id: str, source_family: str,
                        source_mode: str, source_as_of: str, net_km: int,
                        covered_range: tuple[int, int],
                        signed_date: str, stamp_id: str) -> Declaration:
        """把旧季已签页落到冻结账户（模拟年鉴已印事实），内容取自旧报告回查。"""
        acct = self.accounts[account_id]
        if not acct.locked:
            raise ValueError("seed_historical 仅用于已冻结旧季账户")
        family = self._family_for(account_id, acct.period_id, flight)
        decl = Declaration(
            declaration_id=self._next_decl_id(), account_id=account_id,
            airport_id=acct.airport_id, kind=acct.kind,
            jurisdiction=acct.jurisdiction, period_id=acct.period_id,
            season=acct.season, flight=flight, family=family, version=1,
            supersedes_declaration=None, stamp_id=stamp_id,
            signed_date=signed_date, source_report_id=source_report_id,
            source_family=source_family, source_mode=source_mode,
            source_as_of=source_as_of, net_km=net_km,
            covered_range=covered_range, union_net_km=net_km,
            witness_refs=(), status=RESOLVED, reason=None, proof=None,
            per_piece=())
        self.declarations.append(decl)
        self._persist(decl)
        return decl

    # ------------------------------------------------------------ 源报告/片
    def _source_report(self, req: RegistrationRequest,
                       certifier: Certifier
                       ) -> tuple[Issuance | None, str | None]:
        if req.source_report_ref:
            path = os.path.join(self.store_dir, "reports",
                                f"{req.source_report_ref}.json")
            if not os.path.exists(path):
                return None, SOURCE_NOT_PROVEN
            return self._read_report(req.source_report_ref), None
        certifier.blocks.verify()
        issued = certifier.submit_merge(
            flight=req.flight, airport_id=req.airport_id,
            request_date=req.signed_date, mode=req.mode,
            witnesses=req.witnesses)
        if isinstance(issued, Deferral):
            return None, CERTIFIER_DEFERRED
        return issued, None

    def _read_report(self, ref: str) -> Issuance:
        path = os.path.join(self.store_dir, "reports", f"{ref}.json")
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        raw["covered_range"] = tuple(raw["covered_range"])
        raw["witness_refs"] = tuple(raw["witness_refs"])
        return Issuance(**raw)

    def _per_piece(self, report: Issuance) -> tuple[AttributedPiece, ...]:
        piece_ids = set()
        for seg in report.station_detail.get("segments", []):
            for src in seg["sources"]:
                if ":" in src:
                    piece_ids.add(src.rsplit(":", 1)[1])
        out, seen = [], set()
        for block in Certifier(self.store_dir).blocks:
            for p in block.pieces:
                if p.piece_id in piece_ids and p.piece_id not in seen:
                    seen.add(p.piece_id)
                    out.append(AttributedPiece(p.piece_id, p.reporter,
                                               p.start_km, p.end_km,
                                               p.order_no))
        return tuple(out)

    # ------------------------------------------------------------ 小工具
    def _family_for(self, account_id: str, period_id: str,
                    flight: str) -> str:
        path = os.path.join(self.store_dir, "ledger_families.json")
        mapping = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                mapping = json.load(fh)
        key = f"{account_id}|{period_id}|{flight}"
        if key not in mapping:
            mapping[key] = f"FAM-{len(mapping) + 1:04X}"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(mapping, fh, ensure_ascii=False, indent=2)
        return mapping[key]

    def _latest(self, account_id: str, family: str) -> Declaration | None:
        pool = [d for d in self.declarations
                if d.account_id == account_id and d.family == family
                and d.version > 0]
        pool += [d for d in self.pending.values()
                 if d.account_id == account_id and d.family == family]
        return max(pool, key=lambda d: d.version) if pool else None
