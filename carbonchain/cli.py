"""两个可实际运行的业务入口。

入口一（批外客户递合并请求，收到新报告或按原编号回查延办）::

    python -m carbonchain.cli request --store <工作区> --flight <航班> \\
        --airport <机场账户> --date <出证日> --mode trustee|witness

入口二（按原编号回查；机场拿站级公开视图，审计/受托持授权看明细）::

    python -m carbonchain.cli query --store <工作区> --ref <RQ-/RPT-编号> \\
        --requester <主体> [--detail] [--on-day <日期>]

协会发布簿入口（受理联合/本地声明、核对占位、订阅者按号回查）::

    python -m carbonchain.cli assoc register --store <工作区> ...
    python -m carbonchain.cli assoc probe --store <工作区> --airport XIN ...
    python -m carbonchain.cli assoc query --store <工作区> --ref DCL-0001
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .authority import DEFERRED, ISSUED, Certifier, Deferral, Issuance
from .bootstrap import build_calculation_demo, build_disclosure_demo
from .station import TRUSTEE_MODE, WITNESS_MODE
from .association import (
    ClaimRange,
    RegistrationRequest,
    DEFERRED as ASSOC_DEFERRED,
    NO_NEW_KM,
)
from .assoc_demo import build_association_ledger, build_association_store


def _cmd_init(args: argparse.Namespace) -> int:
    if args.demo == "calc":
        ids = build_calculation_demo(args.store)
    elif args.demo == "disclosure":
        ids = build_disclosure_demo(args.store)
    else:
        ids = build_association_store(args.store)
        build_association_ledger(args.store)
    print(json.dumps({"store": args.store, "demo": args.demo,
                      "piece_ids": ids}, ensure_ascii=False, indent=2))
    return 0


def _cmd_request(args: argparse.Namespace) -> int:
    certifier = Certifier(args.store)
    witnesses = (certifier.registry.witnesses_for(args.flight, args.date)
                 if args.mode == WITNESS_MODE else None)
    outcome = certifier.submit_merge(
        flight=args.flight, airport_id=args.airport,
        request_date=args.date, mode=args.mode, witnesses=witnesses)
    if isinstance(outcome, Deferral):
        payload = {"outcome": DEFERRED, **asdict(outcome)}
    else:
        assert isinstance(outcome, Issuance)
        payload = {"outcome": ISSUED, "report": asdict(outcome)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["outcome"] == ISSUED else 2


def _cmd_query(args: argparse.Namespace) -> int:
    certifier = Certifier(args.store)
    try:
        result = certifier.query(
            args.ref, requester=args.requester,
            detail=args.detail, on_day=args.on_day)
    except KeyError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _parse_span(text: str) -> tuple[int, int]:
    lo, hi = text.split("-")
    return (int(lo), int(hi))


def _parse_claim(text: str) -> ClaimRange:
    coords, from_day, to_day = text.split(":")
    start, end = _parse_span(coords)
    return ClaimRange(start, end, from_day, to_day)


def _cmd_assoc_register(args: argparse.Namespace) -> int:
    ledger = build_association_ledger(args.store)
    req = RegistrationRequest(
        airport_id=args.airport, account_kind=args.kind,
        period_id=args.period, jurisdiction=args.jurisdiction,
        signed_date=args.date, flight=args.flight, mode=args.mode,
        claims=tuple(_parse_claim(c) for c in args.claim),
        expected_net_km=args.expected_net,
        source_report_ref=args.source_report,
        local_reporter=args.local_reporter,
        expected_other_signed_km=args.other_signed,
        stamp_id=args.stamp, subscription_id=args.subscription,
        pending_range=_parse_span(args.pending) if args.pending else None)
    decl = ledger.register(req)
    payload = {"status": decl.status, "declaration_id": decl.declaration_id,
               "reason": decl.reason, "net_km": decl.net_km,
               "covered_range": list(decl.covered_range),
               "account_id": decl.account_id}
    if decl.proof:
        payload["proof"] = asdict(decl.proof)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if decl.status in ("resolved", NO_NEW_KM) else 2


def _cmd_assoc_probe(args: argparse.Namespace) -> int:
    ledger = build_association_ledger(args.store)
    result = ledger.probe(args.airport, args.kind, args.period,
                          _parse_span(args.range), flight=args.flight)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] != "segment-unproven" else 1


def _cmd_assoc_query(args: argparse.Namespace) -> int:
    ledger = build_association_ledger(args.store)
    try:
        result = ledger.query(args.ref)
    except KeyError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="carbonchain",
        description="虚构交通链碳排里程归集与出证（两个业务入口）")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="从零造一个演示工作区（固定小区块源）")
    init.add_argument("--store", required=True, help="工作区目录")
    init.add_argument("--demo", required=True,
                      choices=["calc", "disclosure", "association"])
    init.set_defaults(func=_cmd_init)

    req = sub.add_parser("request", help="入口一：递交合并请求")
    req.add_argument("--store", required=True, help="工作区目录")
    req.add_argument("--flight", required=True)
    req.add_argument("--airport", required=True)
    req.add_argument("--date", required=True, help="出证日 YYYY-MM-DD")
    req.add_argument("--mode", required=True,
                     choices=[TRUSTEE_MODE, WITNESS_MODE])
    req.set_defaults(func=_cmd_request)

    qry = sub.add_parser("query", help="入口二：按原编号回查")
    qry.add_argument("--store", required=True, help="工作区目录")
    qry.add_argument("--ref", required=True, help="RQ-xxxx 或 RPT-xxxx-xxx")
    qry.add_argument("--requester", required=True,
                     help="查询主体（机场账户/审计人/受托席/承运商）")
    qry.add_argument("--detail", action="store_true",
                     help="请求分段来历（按查询日重新验权）")
    qry.add_argument("--on-day", default=None,
                     help="验权日期 YYYY-MM-DD，默认系统当天")
    qry.set_defaults(func=_cmd_query)

    assoc = sub.add_parser("assoc", help="协会发布簿：受理、核对、回查")
    asub = assoc.add_subparsers(dest="assoc_command", required=True)

    areg = asub.add_parser("register", help="受理一张联合/本地声明")
    for name in ("--store", "--airport", "--kind", "--period",
                 "--jurisdiction", "--date", "--flight", "--mode"):
        areg.add_argument(name, required=True)
    areg.add_argument("--claim", action="append", required=True,
                      metavar="START-END:FROM:TO",
                      help="公里段与证明材料生效时间域，可多次")
    areg.add_argument("--expected-net", type=int, required=True)
    areg.add_argument("--source-report", default=None)
    areg.add_argument("--local-reporter", default=None)
    areg.add_argument("--other-signed", type=int, default=0)
    areg.add_argument("--stamp", default=None)
    areg.add_argument("--subscription", default=None)
    areg.add_argument("--pending", default=None, metavar="START-END")
    areg.set_defaults(func=_cmd_assoc_register)

    aprobe = asub.add_parser("probe", help="另递好申请：核对是否已被占位")
    aprobe.add_argument("--store", required=True)
    aprobe.add_argument("--airport", required=True)
    aprobe.add_argument("--kind", required=True, choices=["combined", "local"])
    aprobe.add_argument("--period", required=True)
    aprobe.add_argument("--flight", default=None)
    aprobe.add_argument("--range", required=True, metavar="START-END")
    aprobe.set_defaults(func=_cmd_assoc_probe)

    aqry = asub.add_parser("query", help="订阅者按号回查")
    aqry.add_argument("--store", required=True)
    aqry.add_argument("--ref", required=True)
    aqry.set_defaults(func=_cmd_assoc_query)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
