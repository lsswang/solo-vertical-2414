"""协会发布簿的可执行验收：归属、单一负责人、旧季冻结、换版、回查。

对应题面规则：
- 季度碳披露究竟记在哪一本账（联合账 vs 本地账）。
- 同一已归属区间不得被两份季度声明各自重算（本账已锁 / 他账已归属 / 待补占位）。
- 联合上账落实共认区间单一负责人；本站发布证明未并入他台待补段。
- 旧季已印年鉴的声明保留原版本、账户与里程；新授权不得补改旧季。
- 换一次源报告生效范围、换一次本站资格或订阅范围，旧声明不动。
- 现场只有一个可用发布章时选定一个范围进一本真实账，另一份好申请核对占位。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from carbonchain.association import (
    ACCOUNT_FROZEN,
    AIRPORT_NOT_QUALIFIED_IN_PERIOD,
    APPEARS_ALREADY_ATTRIBUTED,
    BOTH_SIDES_PROVEN,
    DEFERRED,
    EXPECTED_KM_MISMATCH,
    LEDGER_COMBINED,
    LEDGER_LOCAL,
    LOCAL_OVERLAPS_ATTRIBUTED,
    LOCAL_PARTS_ONLY,
    NO_NEW_KM,
    OTHER_SEGMENT_PENDING,
    PENDING,
    RESOLVED,
    RANGE_TIME_DOMAIN_OUT_OF_PERIOD,
    SUBSCRIPTION_OUT_OF_THESE_RANGES,
    ClaimRange,
    RegistrationRequest,
)
from carbonchain.assoc_demo import (
    ACCT_COMBINED,
    ACCT_LOCAL_XIN,
    ACCT_OLD_SEASON,
    AIRPORT_XIN,
    AIRPORT_YUN,
    CARRIER_A,
    CARRIER_B,
    D_OLD_SIGNED,
    D_SEASON_CLOSE,
    D_SIGN_FIRST,
    D_SIGN_SEAL,
    FLIGHT,
    OLD_FLIGHT,
    STAMP_OLD,
    STAMP_XIN_V2,
    SUB_XIN_V2,
    build_association_ledger,
    build_association_store,
)
from carbonchain.authority import Certifier


def _claim(start, end, frm="2026-07-02", to=D_SIGN_SEAL):
    return ClaimRange(start, end, frm, to)


class AssociationTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.info = build_association_store(self.dir)
        self.ledger = build_association_ledger(self.dir)
        # 旧季已印年鉴页：从旧报告回查取材落库
        self.old = self.ledger.seed_historical(
            account_id=ACCT_OLD_SEASON, flight=OLD_FLIGHT,
            source_report_id=self.info["old_report"], source_family="RPT-0001",
            source_mode="trustee", source_as_of=D_OLD_SIGNED,
            net_km=self.info["old_net"], covered_range=(0, 90),
            signed_date=D_OLD_SIGNED, stamp_id=STAMP_OLD)

    def tearDown(self):
        self.tmp.cleanup()

    # 便捷入口 -----------------------------------------------------------
    def req(self, **kw):
        base = dict(airport_id=AIRPORT_XIN, account_kind=LEDGER_COMBINED,
                    period_id="Q3-2026", jurisdiction="JH-NORTH",
                    signed_date=D_SIGN_SEAL, flight=FLIGHT, mode="trustee",
                    claims=(_claim(0, 100),),
                    expected_net_km=100,
                    source_report_ref=self.info["first_report"])
        base.update(kw)
        return RegistrationRequest(**base)

    def local_req(self, **kw):
        base = dict(airport_id=AIRPORT_XIN, account_kind=LEDGER_LOCAL,
                    period_id="Q3-2026", jurisdiction="JH-NORTH",
                    signed_date=D_SIGN_FIRST, flight=FLIGHT, mode="trustee",
                    claims=(_claim(0, 80, to=D_SIGN_FIRST),),
                    expected_net_km=80,
                    source_report_ref=self.info["first_report"],
                    local_reporter=CARRIER_A)
        base.update(kw)
        return RegistrationRequest(**base)

    def balance(self, account_id):
        with open(self.ledger.balance_path(account_id), encoding="utf-8") as fh:
            return json.load(fh)


class LedgerLocation(AssociationTestBase):
    """季度碳披露究竟记在哪一本账。"""

    def test_local_chapter_signs_only_own_site_part(self):
        decl = self.ledger.register(self.local_req())
        self.assertEqual(decl.status, RESOLVED)
        self.assertEqual(decl.net_km, 80)
        self.assertEqual(decl.covered_range, (0, 80))
        self.assertEqual(decl.proof.resolution, LOCAL_PARTS_ONLY)
        self.assertTrue(decl.proof.single_responsible)
        # 共认 60-80 被本站申报覆盖包含，但仍只在本账记一次
        self.assertEqual(decl.proof.shared_ranges, ((60, 80),))
        self.assertEqual(self.balance(ACCT_LOCAL_XIN)["attributed_net_km"], 80)

    def test_local_chapter_cannot_sign_into_other_site_segment(self):
        # 甲台本地章申请 0-100：80-100 不在甲台申报人覆盖内
        decl = self.ledger.register(self.local_req(
            claims=(_claim(0, 100, to=D_SIGN_FIRST),), expected_net_km=100))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, LOCAL_OVERLAPS_ATTRIBUTED)

    def test_yun_local_signs_its_own_60_100(self):
        decl = self.ledger.register(RegistrationRequest(
            airport_id=AIRPORT_YUN, account_kind=LEDGER_LOCAL,
            period_id="Q3-2026", jurisdiction="JH-SOUTH",
            signed_date=D_SIGN_SEAL, flight=FLIGHT, mode="trustee",
            claims=(_claim(60, 100, frm="2026-07-03"),),
            expected_net_km=40, source_report_ref=self.info["first_report"],
            local_reporter=CARRIER_B))
        self.assertEqual(decl.status, RESOLVED)
        self.assertEqual(decl.net_km, 40)
        self.assertEqual(decl.proof.resolution, LOCAL_PARTS_ONLY)


class SingleOwner(AssociationTestBase):
    """一份已归属区间不得两份季度声明各自重算。"""

    def test_combined_proves_both_sides_full_union(self):
        decl = self.ledger.register(self.req())
        self.assertEqual(decl.status, RESOLVED)
        self.assertEqual(decl.net_km, 100)
        self.assertEqual(decl.proof.resolution, BOTH_SIDES_PROVEN)
        self.assertEqual(decl.proof.counted_total_km, 100)
        self.assertTrue(decl.proof.single_responsible)

    def test_second_book_cannot_double_count_attributed_range(self):
        # 本地甲先签 0-80；联合账再据同一并集只补 80-100 隶属差额
        local = self.ledger.register(self.local_req())
        self.assertEqual(local.net_km, 80)
        combined = self.ledger.register(self.req(
            claims=(_claim(0, 100),), expected_net_km=20))
        self.assertEqual(combined.status, RESOLVED)
        self.assertEqual(combined.net_km, 20)
        self.assertEqual(combined.covered_range, (80, 100))
        self.assertEqual(combined.proof.other_side_signed_km, 80)
        self.assertEqual(
            self.balance(ACCT_LOCAL_XIN)["attributed_net_km"]
            + self.balance(ACCT_COMBINED)["attributed_net_km"], 100)

    def test_local_cannot_absorb_combined_attributed_range(self):
        self.ledger.register(self.req())  # 联合账已 0-100 归属
        decl = self.ledger.register(RegistrationRequest(
            airport_id=AIRPORT_YUN, account_kind=LEDGER_LOCAL,
            period_id="Q3-2026", jurisdiction="JH-SOUTH",
            signed_date=D_SIGN_SEAL, flight=FLIGHT, mode="trustee",
            claims=(_claim(60, 100, frm="2026-07-03"),),
            expected_net_km=40, source_report_ref=self.info["first_report"],
            local_reporter=CARRIER_B))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, LOCAL_OVERLAPS_ATTRIBUTED)

    def test_same_account_locked_part_not_recounted(self):
        first = self.ledger.register(self.req(
            claims=(_claim(0, 60),), expected_net_km=60))
        self.assertEqual(first.net_km, 60)
        later = self.ledger.register(self.req(
            claims=(_claim(0, 100, to=D_SEASON_CLOSE),),
            expected_net_km=40, signed_date=D_SEASON_CLOSE))
        self.assertEqual(later.status, RESOLVED)
        self.assertEqual(later.net_km, 40)
        self.assertEqual(later.proof.already_locked_km, 60)
        self.assertEqual(self.balance(ACCT_COMBINED)["attributed_net_km"], 100)

    def test_repeat_of_locked_range_is_no_new_km(self):
        self.ledger.register(self.req())
        repeat = self.ledger.register(self.req(expected_net_km=0))
        self.assertEqual(repeat.status, NO_NEW_KM)
        self.assertEqual(repeat.reason, APPEARS_ALREADY_ATTRIBUTED)
        self.assertEqual(repeat.net_km, 0)

    def test_mismatched_expected_km_defers(self):
        decl = self.ledger.register(self.req(expected_net_km=90))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, EXPECTED_KM_MISMATCH)

    def test_combined_cannot_claim_outside_union(self):
        # 订阅范围只有 0-100，申请 0-120 先在订阅门控被拒
        decl = self.ledger.register(self.req(
            claims=(_claim(0, 120),), expected_net_km=120))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, SUBSCRIPTION_OUT_OF_THESE_RANGES)


class CombinedWindow(AssociationTestBase):
    """临关账先签本站可证明部分，另一段材料齐备后依法续签。

    读者协议分别承认联合账户与本地账户声明：这里让本站先出一张可证明归属
    的本地声明，再让联合账补齐另一段；两份声明互不重算同一区间。
    """

    def test_sign_local_then_seal_combined_without_double_count(self):
        # 乙台 80-100 待下班查验：联合账先留一个待补占位（不计归属）
        pending = self.ledger.reserve(
            airport_id=AIRPORT_XIN, kind=LEDGER_COMBINED, period_id="Q3-2026",
            flight=FLIGHT, span=(80, 100), signed_date=D_SIGN_FIRST,
            source_report_ref=self.info["first_report"])
        self.assertEqual(pending.status, PENDING)
        # 先签本站可证明的 0-80（本地章）
        local = self.ledger.register(self.local_req())
        self.assertEqual(local.net_km, 80)
        self.assertEqual(local.covered_range, (0, 80))
        # 乙台材料齐备后，联合账续签，只补 80-100；同账户待补占位被吃掉
        seal = self.ledger.register(self.req(
            claims=(_claim(0, 100, to=D_SIGN_SEAL),), expected_net_km=20,
            signed_date=D_SIGN_SEAL))
        self.assertEqual(seal.status, RESOLVED)
        self.assertEqual(seal.net_km, 20)
        self.assertEqual(seal.covered_range, (80, 100))
        self.assertEqual(seal.proof.other_side_signed_km, 80)
        self.assertNotIn(ACCT_COMBINED, self.ledger.pending)
        # 总归属恰为 100，未因续签重复
        self.assertEqual(
            self.balance(ACCT_LOCAL_XIN)["attributed_net_km"]
            + self.balance(ACCT_COMBINED)["attributed_net_km"], 100)

    def test_other_account_pending_blocks_until_material_ready(self):
        # 乙台本地章为 60-100 留待补占位；甲台联合账若想先吞并 60-100
        # 但自身可入账并不覆盖该段 -> 暂候，等另一段材料齐备再续签
        self.ledger.reserve(
            airport_id=AIRPORT_YUN, kind=LEDGER_LOCAL, period_id="Q3-2026",
            flight=FLIGHT, span=(60, 100), signed_date=D_SIGN_FIRST,
            source_report_ref=self.info["first_report"])
        early = self.ledger.register(self.req(
            claims=(_claim(80, 100, to=D_SIGN_SEAL),), expected_net_km=20))
        # 80-100 落在 YUN 待补 60-100 内且本联合账自身不铺满整段 -> 暂候
        self.assertEqual(early.status, DEFERRED)
        self.assertEqual(early.reason, OTHER_SEGMENT_PENDING)

    def test_own_pending_hold_survives_partial_signature(self):
        # 联合账为 80-100 留待补；先只签 0-60 不覆盖它 -> 占位保留
        self.ledger.reserve(
            airport_id=AIRPORT_XIN, kind=LEDGER_COMBINED, period_id="Q3-2026",
            flight=FLIGHT, span=(80, 100), signed_date=D_SIGN_FIRST,
            source_report_ref=self.info["first_report"])
        partial = self.ledger.register(self.req(
            claims=(_claim(0, 60, to=D_SIGN_FIRST),), expected_net_km=60,
            signed_date=D_SIGN_FIRST))
        self.assertEqual(partial.net_km, 60)
        self.assertIn(ACCT_COMBINED, self.ledger.pending)
        # 再签完整 0-100 覆盖待补段 -> 占位失效且只补 40
        seal = self.ledger.register(self.req(
            claims=(_claim(0, 100, to=D_SIGN_SEAL),), expected_net_km=40))
        self.assertEqual(seal.net_km, 40)
        self.assertNotIn(ACCT_COMBINED, self.ledger.pending)


class OldSeasonFreeze(AssociationTestBase):
    """旧季已印刷年鉴的声明保留原版本、账户与里程。"""

    def test_old_page_keeps_version_account_and_km(self):
        view = self.ledger.historical_view(self.old.declaration_id)
        self.assertEqual(view["net_km"], 90)
        self.assertEqual(list(view["covered_range"]), [0, 90])
        self.assertEqual(view["season"], "Q2-2026")
        self.assertEqual(view["account_id"], ACCT_OLD_SEASON)

    def test_old_account_rejects_new_declaration(self):
        decl = self.ledger.register(self.req(
            account_kind=LEDGER_LOCAL,
            period_id="Q2-2026", jurisdiction="JH-NORTH",
            signed_date=D_OLD_SIGNED, flight=OLD_FLIGHT,
            claims=(_claim(0, 90, frm="2026-04-05", to=D_OLD_SIGNED),),
            expected_net_km=90))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, ACCOUNT_FROZEN)

    def test_new_season_auth_cannot_retro_patch_old_season(self):
        # 即便拿 Q3 的合法材料去补旧季，旧季账户仍整体冻结
        before = self.ledger.historical_view(self.old.declaration_id)["net_km"]
        decl = self.ledger.register(self.req(
            account_kind=LEDGER_LOCAL, period_id="Q2-2026",
            jurisdiction="JH-NORTH", signed_date=D_SIGN_SEAL,
            flight=OLD_FLIGHT,
            claims=(_claim(0, 90, frm="2026-04-05", to=D_SIGN_SEAL),),
            expected_net_km=90))
        self.assertEqual(decl.reason, ACCOUNT_FROZEN)
        self.assertEqual(
            self.ledger.historical_view(self.old.declaration_id)["net_km"],
            before)


class EffectivityAndQualification(AssociationTestBase):
    """换一次源报告生效范围，再独立换资格或订阅范围。"""

    def test_source_report_effectivity_swap_uses_new_as_of(self):
        late = Certifier(self.dir).submit_merge(
            flight=FLIGHT, airport_id=AIRPORT_XIN,
            request_date=D_SEASON_CLOSE, mode="trustee")
        decl = self.ledger.register(self.req(
            source_report_ref=late.report_id,
            claims=(_claim(0, 100, to=D_SEASON_CLOSE),),
            signed_date=D_SEASON_CLOSE))
        self.assertEqual(decl.status, RESOLVED)
        self.assertEqual(decl.source_as_of, D_SEASON_CLOSE)
        # 旧季页不受本次换版影响
        self.assertEqual(
            self.ledger.historical_view(self.old.declaration_id)["net_km"], 90)

    def test_subscription_scope_swap_old_declaration_untouched(self):
        first = self.ledger.register(self.req())
        self.assertEqual(first.net_km, 100)
        # 订阅范围收窄到 0-90 后，90-100 不在新订阅范围
        narrow = self.ledger.register(self.req(
            claims=(_claim(90, 100, to=D_SIGN_SEAL),), expected_net_km=10,
            subscription_id=SUB_XIN_V2, stamp_id=STAMP_XIN_V2))
        self.assertEqual(narrow.status, DEFERRED)
        self.assertEqual(narrow.reason, SUBSCRIPTION_OUT_OF_THESE_RANGES)
        # 已签声明 0-100 原样保留
        self.assertEqual(
            list(self.ledger.historical_view(
                first.declaration_id)["covered_range"]), [0, 100])

    def test_qualification_swap_blocks_new_signature(self):
        # 该法区该季资格换成别辖区的（区域不再匹配）
        from carbonchain.association import Qualification
        self.ledger.qualifiers = [
            Qualification(AIRPORT_XIN, "JH-NORTH", "Q3-2026", "SOUTH-GRID",
                          "2026-07-01", "2026-09-30")]
        decl = self.ledger.register(self.req())
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, AIRPORT_NOT_QUALIFIED_IN_PERIOD)

    def test_time_domain_out_of_period_defers(self):
        decl = self.ledger.register(self.req(
            claims=(_claim(0, 100, frm="2026-06-01"),), expected_net_km=100))
        self.assertEqual(decl.status, DEFERRED)
        self.assertEqual(decl.reason, RANGE_TIME_DOMAIN_OUT_OF_PERIOD)


class SoleStamp(AssociationTestBase):
    """现场只有一个可用发布章：选一个范围进一本真实账，另一份核对占位。"""

    def test_pick_one_real_book_and_probe_other(self):
        # 唯一的联合发布章把 0-100 记进联合账
        real = self.ledger.register(self.req())
        self.assertEqual(real.status, RESOLVED)
        self.assertEqual(real.account_id, ACCT_COMBINED)
        # 另递一份好申请（同一 60-100）只核对：已被上一声明占位
        probe = self.ledger.probe(AIRPORT_YUN, LEDGER_LOCAL, "Q3-2026",
                                  (60, 100), flight=FLIGHT)
        self.assertEqual(probe["status"], APPEARS_ALREADY_ATTRIBUTED)
        self.assertEqual(probe["re_kilometres"], 0)
        owner_ids = [o["declaration_id"] for o in probe["occupied_by"]]
        self.assertEqual(owner_ids, [real.declaration_id])

    def test_probe_marks_pending_hold(self):
        self.ledger.reserve(
            airport_id=AIRPORT_XIN, kind=LEDGER_COMBINED, period_id="Q3-2026",
            flight=FLIGHT, span=(80, 100), signed_date=D_SIGN_FIRST,
            source_report_ref=self.info["first_report"])
        probe = self.ledger.probe(AIRPORT_XIN, LEDGER_COMBINED, "Q3-2026",
                                  (80, 100), flight=FLIGHT)
        self.assertEqual(probe["status"], APPEARS_ALREADY_ATTRIBUTED)
        self.assertEqual(probe["occupied_by"][0]["state"], "pending")


class ActualIntakeAndQuery(AssociationTestBase):
    """协会实际受理、声明签出及订阅者按号回查，不依赖手工抄表。"""

    def test_declaration_queryable_by_id(self):
        decl = self.ledger.register(self.req())
        view = self.ledger.query(decl.declaration_id)
        self.assertEqual(view["view"], "declaration")
        self.assertEqual(view["net_km"], 100)
        self.assertEqual(view["status"], RESOLVED)

    def test_account_balance_queryable_and_derived(self):
        self.ledger.register(self.req())
        view = self.ledger.query(ACCT_COMBINED)
        self.assertEqual(view["view"], "ledger-account")
        self.assertEqual(view["attributed_net_km"], 100)
        self.assertEqual(view["remaining_km"], 0)

    def test_pending_queryable(self):
        self.ledger.reserve(
            airport_id=AIRPORT_XIN, kind=LEDGER_COMBINED, period_id="Q3-2026",
            flight=FLIGHT, span=(80, 100), signed_date=D_SIGN_FIRST,
            source_report_ref=self.info["first_report"])
        pending = next(iter(self.ledger.pending.values()))
        view = self.ledger.query(pending.declaration_id)
        self.assertEqual(view["view"], "pending-declaration")
        self.assertEqual(view["covered_range"], [80, 100])

    def test_deferral_queryable_by_id(self):
        decl = self.ledger.register(self.req(expected_net_km=90))
        view = self.ledger.query(decl.declaration_id)
        self.assertEqual(view["status"], DEFERRED)
        self.assertEqual(view["reason"], EXPECTED_KM_MISMATCH)

    def test_reopening_ledger_preserves_signed_state(self):
        decl = self.ledger.register(self.req())
        reopened = build_association_ledger(self.dir)
        view = reopened.query(decl.declaration_id)
        self.assertEqual(view["net_km"], 100)
        self.assertEqual(reopened.query(ACCT_COMBINED)["attributed_net_km"], 100)
        # 旧季页也能在重开后回查到原里程
        self.assertEqual(
            reopened.historical_view(self.old.declaration_id)["net_km"], 90)

    def test_decisions_log_records_intake_actions(self):
        self.ledger.register(self.req())
        self.ledger.probe(AIRPORT_XIN, LEDGER_COMBINED, "Q3-2026",
                          (0, 100), flight=FLIGHT)
        log_path = os.path.join(self.dir, "decisions.jsonl")
        with open(log_path, encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh]
        actions = {e["action"] for e in entries}
        self.assertIn("sign", actions)
        self.assertIn("probe", actions)

    def test_witness_source_report_feeds_combined(self):
        witness = Certifier(self.dir).submit_merge(
            flight=FLIGHT, airport_id=AIRPORT_XIN,
            request_date=D_SIGN_SEAL, mode="witness")
        decl = self.ledger.register(self.req(
            mode="witness", source_report_ref=witness.report_id,
            claims=(_claim(0, 100, frm="2026-08-15", to=D_SIGN_SEAL),)))
        self.assertEqual(decl.status, RESOLVED)
        self.assertEqual(decl.source_mode, "witness")
        self.assertEqual(decl.witness_refs, ("WIT-A-1", "WIT-B-1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
