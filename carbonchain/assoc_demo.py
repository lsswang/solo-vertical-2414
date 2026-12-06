"""协会发布簿的合成机场演练：整数里程、虚构机场、固定少量站点。

演练把两座训练机场都报了同一段共认训练航程的情形搬到账面上：

- `XIN` 新桥训练机场（甲台），`YUN` 云岭训练机场（乙台），同一共享航班
  `CAX-7788`，共认段 60–80 复核。甲独占 0–60，乙独占 80–100。
- 本季联合账户（甲台牵头）把 0–100 的共认并集按单一负责上账；本地账户
  只能拿甲台自己的 0–80，且必须证明没有把乙台待补的 80–100 并进来。
- 上一季已印年鉴的旧季账户整体冻结，保留原版本与里程。
"""

from __future__ import annotations

import os

from .authority import (
    AirportConfig,
    CoordinateSet,
    Grant,
    GrantKind,
    MergerContract,
    Registry,
    ReportingPeriod,
    TrusteeSeat,
    WitnessRecord,
)
from .authority import Certifier
from .blocks import BlockStore
from .model import Label
from .association import (
    AssociationLedger,
    LedgerAccount,
    Qualification,
    Stamp,
    Subscription,
    LEDGER_COMBINED,
    LEDGER_LOCAL,
)

FLIGHT = "CAX-7788"
OLD_FLIGHT = "CAX-7001"       # 上一季已签页引用的另一条训练航程
SEGMENT = "SEG-MAIN-1"
CARRIER_A = "CARRIER-XIN"     # 甲台申报人
CARRIER_B = "CARRIER-YUN"     # 乙台申报人
TRUSTEE = "TRUSTEE-1"

AIRPORT_XIN = "XIN"           # 新桥训练机场（甲台）
AIRPORT_YUN = "YUN"           # 云岭训练机场（乙台）
CSET = "CSET-SHARED-1"

# 当前季（2026 Q3）
Q3_START, Q3_END = "2026-07-01", "2026-09-30"
# 上一季（2026 Q2，已印年鉴）
Q2_START, Q2_END = "2026-04-01", "2026-06-30"

D_SIGN_FIRST = "2026-08-20"     # 先签本站可证明归属部分
D_SIGN_SEAL = "2026-09-10"      # 另一段齐备后续签联合
D_SEASON_CLOSE = "2026-09-28"   # 季末关账
D_OLD_SIGNED = "2026-06-20"     # 旧季已签页的签发日


def build_association_store(store_dir: str) -> dict:
    """构造固定小区块源 + 注册表 + 出证方已签的源报告。"""
    os.makedirs(store_dir, exist_ok=True)
    store = BlockStore.create(store_dir, max_pieces_per_block=2)

    p_a = store.append_piece(
        flight=FLIGHT, segment=SEGMENT, start_km=0, end_km=80,
        label=Label.OFFICIAL, reporter=CARRIER_A, order_no="OA-100",
        effective_from="2026-07-02", signature="sig-A-100")
    p_b = store.append_piece(
        flight=FLIGHT, segment=SEGMENT, start_km=60, end_km=100,
        label=Label.OFFICIAL, reporter=CARRIER_B, order_no="OB-200",
        effective_from="2026-07-03", signature="sig-B-200")
    p_maint = store.append_piece(
        flight=FLIGHT, segment="SEG-MAINT-9", start_km=90, end_km=95,
        label=Label.MAINTENANCE, reporter=CARRIER_A, order_no="OA-101",
        effective_from="2026-07-04", signature="sig-A-101")
    # 上一季已签页引用的另一条训练航程（Q2）
    store.append_piece(
        flight=OLD_FLIGHT, segment=SEGMENT, start_km=0, end_km=70,
        label=Label.OFFICIAL, reporter=CARRIER_A, order_no="OA-OLD",
        effective_from="2026-04-05", signature="sig-A-OLD")
    store.append_piece(
        flight=OLD_FLIGHT, segment=SEGMENT, start_km=50, end_km=90,
        label=Label.OFFICIAL, reporter=CARRIER_B, order_no="OB-OLD",
        effective_from="2026-04-06", signature="sig-B-OLD")

    registry = Registry(
        airports={
            AIRPORT_XIN: AirportConfig(
                airport_id=AIRPORT_XIN, disclosure_grain="station-level",
                org_merge_approved_at="2025-12-15",
                periods=[ReportingPeriod("Q2-2026", Q2_START, Q2_END),
                         ReportingPeriod("Q3-2026", Q3_START, Q3_END)]),
            AIRPORT_YUN: AirportConfig(
                airport_id=AIRPORT_YUN, disclosure_grain="station-level",
                org_merge_approved_at="2025-12-15",
                periods=[ReportingPeriod("Q2-2026", Q2_START, Q2_END),
                         ReportingPeriod("Q3-2026", Q3_START, Q3_END)]),
        },
        contracts=[MergerContract(
            contract_id="MC-7788", flight=FLIGHT,
            parties=(CARRIER_A, CARRIER_B), auth_from="2026-04-01"),
            MergerContract(
                contract_id="MC-7001", flight=OLD_FLIGHT,
                parties=(CARRIER_A, CARRIER_B), auth_from="2026-04-01")],
        grants=[
            Grant(grant_id="G-A-DETAIL", reporter=CARRIER_A,
                  kind=GrantKind.DETAIL, valid_from="2026-04-01",
                  valid_to=None),
            Grant(grant_id="G-B-DETAIL", reporter=CARRIER_B,
                  kind=GrantKind.DETAIL, valid_from="2026-04-01",
                  valid_to=None),
            Grant(grant_id="G-A-WIT", reporter=CARRIER_A,
                  kind=GrantKind.WITNESS, valid_from="2026-08-15",
                  valid_to=None, coordinate_set_id=CSET),
            Grant(grant_id="G-B-WIT", reporter=CARRIER_B,
                  kind=GrantKind.WITNESS, valid_from="2026-08-15",
                  valid_to=None, coordinate_set_id=CSET),
        ],
        coordinate_sets={
            CSET: CoordinateSet(coordinate_set_id=CSET, flight=FLIGHT,
                                parties=(CARRIER_A, CARRIER_B),
                                approved_at="2026-08-15"),
        },
        trustee=TrusteeSeat(trustee_id=TRUSTEE),
        auditors=[],
        witnesses=[
            WitnessRecord(witness_id="WIT-A-1", flight=FLIGHT,
                          reporter=CARRIER_A, segment=SEGMENT,
                          start_km=0, end_km=80, coordinate_set_id=CSET,
                          signature="wit-A", effective_from="2026-08-15"),
            WitnessRecord(witness_id="WIT-B-1", flight=FLIGHT,
                          reporter=CARRIER_B, segment=SEGMENT,
                          start_km=60, end_km=100, coordinate_set_id=CSET,
                          signature="wit-B", effective_from="2026-08-15"),
        ],
    )
    registry.save(os.path.join(store_dir, "registry.json"))

    # 出证方先签出两张源报告：旧季（另一条训练航程）、本季（供协会回查取材）
    cert = Certifier(store_dir)
    old = cert.submit_merge(flight=OLD_FLIGHT, airport_id=AIRPORT_XIN,
                            request_date=D_OLD_SIGNED, mode="trustee")
    first = cert.submit_merge(flight=FLIGHT, airport_id=AIRPORT_XIN,
                             request_date=D_SIGN_FIRST, mode="trustee")
    return {
        "p_a": p_a.piece_id, "p_b": p_b.piece_id,
        "p_maint": p_maint.piece_id,
        "old_report": old.report_id, "first_report": first.report_id,
        "first_family": first.family,
        "first_net": first.net_km,
        "old_net": old.net_km,
    }


# ---------------------------------------------------------------- 协会账本
ACCT_COMBINED = f"{AIRPORT_XIN}:{LEDGER_COMBINED}@Q3-2026"
ACCT_LOCAL_XIN = f"{AIRPORT_XIN}:{LEDGER_LOCAL}@Q3-2026"
ACCT_LOCAL_YUN = f"{AIRPORT_YUN}:{LEDGER_LOCAL}@Q3-2026"
ACCT_OLD_SEASON = f"{AIRPORT_XIN}:{LEDGER_LOCAL}@Q2-2026"

STAMP_XIN = "STAMP-XIN-Q3"
STAMP_XIN_V2 = "STAMP-XIN-Q3-V2"
STAMP_YUN = "STAMP-YUN-Q3"
STAMP_OLD = "STAMP-XIN-Q2"

SUB_XIN = "SUB-XIN-Q3"
SUB_XIN_V2 = "SUB-XIN-Q3-V2"
SUB_YUN = "SUB-YUN-Q3"
SUB_OLD = "SUB-XIN-Q2"


def build_association_ledger(store_dir: str | None = None,
                             base_dir: str | None = None) -> AssociationLedger:
    """在已有 source 工作区上开协会发布簿的四本账。

    账户
    - XIN/combined：甲台牵头联合账户，公开订阅 0–100，联合共认区间统一归属。
    - XIN/local：甲台本地账户，订阅 0–80，只能上本站申报人自己的段。
    - YUN/local：乙台本地账户，订阅 60–100。
    - XIN/local@Q2：旧季已印年鉴账户，整体冻结。
    """
    base_dir = base_dir or store_dir
    accounts = [
        LedgerAccount(
            account_id=ACCT_COMBINED, airport_id=AIRPORT_XIN,
            kind=LEDGER_COMBINED, jurisdiction="JH-NORTH",
            period_id="Q3-2026", period_dates=(Q3_START, Q3_END),
            scope_km=(0, 100), region="NORTH-GRID", stamp_id=STAMP_XIN,
            subscription_id=SUB_XIN),
        LedgerAccount(
            account_id=ACCT_LOCAL_XIN, airport_id=AIRPORT_XIN,
            kind=LEDGER_LOCAL, jurisdiction="JH-NORTH",
            period_id="Q3-2026", period_dates=(Q3_START, Q3_END),
            scope_km=(0, 80), region="NORTH-GRID", stamp_id=STAMP_XIN,
            subscription_id=SUB_XIN),
        LedgerAccount(
            account_id=ACCT_LOCAL_YUN, airport_id=AIRPORT_YUN,
            kind=LEDGER_LOCAL, jurisdiction="JH-SOUTH",
            period_id="Q3-2026", period_dates=(Q3_START, Q3_END),
            scope_km=(60, 100), region="SOUTH-GRID", stamp_id=STAMP_YUN,
            subscription_id=SUB_YUN),
        LedgerAccount(
            account_id=ACCT_OLD_SEASON, airport_id=AIRPORT_XIN,
            kind=LEDGER_LOCAL, jurisdiction="JH-NORTH",
            period_id="Q2-2026", period_dates=(Q2_START, Q2_END),
            scope_km=(0, 90), region="NORTH-GRID", stamp_id=STAMP_OLD,
            subscription_id=SUB_OLD, season="Q2-2026", locked=True),
    ]
    stamps = [
        Stamp(STAMP_XIN, AIRPORT_XIN, "2026-07-01", None),
        Stamp(STAMP_XIN_V2, AIRPORT_XIN, "2026-09-01", None),
        Stamp(STAMP_YUN, AIRPORT_YUN, "2026-07-01", None),
        Stamp(STAMP_OLD, AIRPORT_XIN, "2026-04-01", "2026-07-01"),
    ]
    subscriptions = [
        Subscription(SUB_XIN, AIRPORT_XIN, (0, 100),
                     "2026-07-01", None),
        Subscription(SUB_XIN_V2, AIRPORT_XIN, (0, 90),
                     "2026-09-01", None),
        Subscription(SUB_YUN, AIRPORT_YUN, (60, 100),
                     "2026-07-01", None),
        Subscription(SUB_OLD, AIRPORT_XIN, (0, 90),
                     "2026-04-01", "2026-07-01"),
    ]
    qualifiers = [
        Qualification(AIRPORT_XIN, "JH-NORTH", "Q3-2026", "NORTH-GRID",
                      Q3_START, Q3_END),
        Qualification(AIRPORT_YUN, "JH-SOUTH", "Q3-2026", "SOUTH-GRID",
                      Q3_START, Q3_END),
        Qualification(AIRPORT_XIN, "JH-NORTH", "Q2-2026", "NORTH-GRID",
                      Q2_START, Q2_END),
    ]
    periods = {
        "Q3-2026": ReportingPeriod("Q3-2026", Q3_START, Q3_END),
        "Q2-2026": ReportingPeriod("Q2-2026", Q2_START, Q2_END),
    }
    return AssociationLedger(base_dir, accounts, stamps, subscriptions,
                             qualifiers, periods)
