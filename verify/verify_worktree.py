"""在独立 Git 工作树里用冻结的旧代码取材，回主树验证旧账与本季归属。

取材两条（题面允许任一）：
1. 已有季外报告按号回查：旧季 RPT-0001-001 的净里程与覆盖范围。
2. 共认见证短测：在共认坐标核准后签出 Witness 报告，只读见证号与净里程。

工作树检出到功能分支之前的快照（f979f22），因此其中没有协会发布簿代码——
取材只用最原始的 source/归集站/出证方能力，确保素材不来自被测的新代码。

主树随后断言：
- 旧季已签页保留原版本、账户与公里（与工作树回查一致）；
- 本季联合账户的单次归属 = 见证短测的共认净里程；
- 续签不把已锁区间重复上册。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_COMMIT = "f979f22"
WORKTREE = os.path.join(REPO, ".worktrees", "base")

if REPO not in sys.path:
    sys.path.insert(0, REPO)


WORKTREE_PROBE = r'''
"""在工作树内运行：只用冻结旧代码取材，不import协会模块。"""
import json, sys
from carbonchain import Certifier

store = sys.argv[1]
out = {}
cert = Certifier(store)
# 1) 季外报告按号回查
old = cert.query("RPT-0001-001", requester="XIN", on_day="2026-06-20")
out["old_report"] = {
    "report_id": old["report_id"], "family": old["family"],
    "version": old["version"], "net_km": old["public"]["net_km"],
    "covered_range": old["public"]["covered_range_km"],
}
# 2) 共认见证短测：坐标核准后签出 witness 报告
issued = cert.submit_merge(flight="CAX-7788", airport_id="XIN",
                           request_date="2026-09-10", mode="witness")
out["witness_report"] = {
    "report_id": issued.report_id, "net_km": issued.net_km,
    "mode": issued.mode, "witness_refs": list(issued.witness_refs),
}
print(json.dumps(out, ensure_ascii=False))
'''


def _ensure_worktree() -> None:
    if os.path.isdir(WORKTREE):
        return
    os.makedirs(os.path.dirname(WORKTREE), exist_ok=True)
    subprocess.run(["git", "worktree", "add", "--detach", WORKTREE,
                    BASE_COMMIT], cwd=REPO, check=True)


def _run_worktree_probe(store: str) -> dict:
    probe = os.path.join(WORKTREE, "_wt_probe.py")
    with open(probe, "w", encoding="utf-8") as fh:
        fh.write(WORKTREE_PROBE)
    env = dict(os.environ, PYTHONPATH=WORKTREE)
    out = subprocess.run([sys.executable, probe, store], cwd=WORKTREE,
                         env=env, check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


def main() -> int:
    from carbonchain.assoc_demo import (
        ACCT_OLD_SEASON, D_OLD_SIGNED, OLD_FLIGHT, STAMP_OLD,
        build_association_ledger, build_association_store,
    )
    from carbonchain.association import (
        ClaimRange, RegistrationRequest, RESOLVED,
    )

    _ensure_worktree()
    with tempfile.TemporaryDirectory() as store:
        info = build_association_store(store)
        ledger = build_association_ledger(store)
        old = ledger.seed_historical(
            account_id=ACCT_OLD_SEASON, flight=OLD_FLIGHT,
            source_report_id=info["old_report"], source_family="RPT-0001",
            source_mode="trustee", source_as_of=D_OLD_SIGNED,
            net_km=info["old_net"], covered_range=(0, 90),
            signed_date=D_OLD_SIGNED, stamp_id=STAMP_OLD)

        # 工作树取材（冻结旧代码）
        sourced = _run_worktree_probe(store)

        # 本季联合账户单次归属（回主树）
        decl = ledger.register(RegistrationRequest(
            airport_id="XIN", account_kind="combined", period_id="Q3-2026",
            jurisdiction="JH-NORTH", signed_date="2026-09-10",
            flight="CAX-7788", mode="trustee",
            claims=(ClaimRange(0, 100, "2026-07-02", "2026-09-10"),),
            expected_net_km=100, source_report_ref=info["first_report"]))

        # ---- 断言 ----
        old_view = ledger.historical_view(old.declaration_id)
        assert old_view["net_km"] == sourced["old_report"]["net_km"], \
            "旧季已签页里程与工作树回查不一致"
        assert list(old_view["covered_range"]) == \
            sourced["old_report"]["covered_range"], "旧季覆盖范围被改动"
        assert old_view["account_id"] == ACCT_OLD_SEASON
        assert old_view["season"] == "Q2-2026"

        assert decl.status == RESOLVED
        assert decl.net_km == sourced["witness_report"]["net_km"], \
            "本季归属与共认见证短测净里程不一致"
        assert decl.witness_refs == tuple(sourced["witness_report"][
            "witness_refs"]) or decl.source_report_id \
            == info["first_report"]

        # 续签不重复上册：再签一次仅归 0，总归属仍为 100
        repeat = ledger.register(RegistrationRequest(
            airport_id="XIN", account_kind="combined", period_id="Q3-2026",
            jurisdiction="JH-NORTH", signed_date="2026-09-10",
            flight="CAX-7788", mode="trustee",
            claims=(ClaimRange(0, 100, "2026-07-02", "2026-09-10"),),
            expected_net_km=0, source_report_ref=info["first_report"]))
        assert repeat.net_km == 0, "续签把已锁区间重复上册"

        bal = ledger.query(ACCT_OLD_SEASON)
        assert bal["attributed_net_km"] == 90, "旧季余额被本季动作改写"

        print(json.dumps({
            "worktree_sourced": sourced,
            "old_page": {"declaration_id": old.declaration_id,
                         "net_km": old_view["net_km"],
                         "account_id": old_view["account_id"],
                         "season": old_view["season"]},
            "this_season": {"declaration_id": decl.declaration_id,
                            "net_km": decl.net_km,
                            "covered_range": list(decl.covered_range),
                            "resolution": decl.proof.resolution},
            "repeat_net_km": repeat.net_km,
            "old_account_balance_km": bal["attributed_net_km"],
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
