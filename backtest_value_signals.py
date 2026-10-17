"""
=============================================================================
SCRIPT NAME: backtest_value_signals.py
=============================================================================

DESCRIPTION:
    Cap-weighted backtest comparing cheap-half portfolios by standard P/B
    versus P/EconomicBook, benchmarked against the S&P 500. Fetches monthly
    price/market-cap data and annual financial data from Bloomberg for Russell
    1000 constituents, computes Economic Book Value, and runs a rolling
    backtest selecting the cheapest fraction (default 50%) of securities by
    each valuation signal.

INPUT FILES:
    [--pit-membership-csv] (optional):
        Point-in-time Russell 1000 membership CSV with columns (date, security)
        for survivorship-bias-free universe construction.
    Imports from: /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/ebv_pipeline.py
        (FieldChoice, compute_ebv, resolve_field_map)

OUTPUT FILES:
    [--out-dir]/security_panel.csv
        Monthly panel with price, market cap, P/B, EBV metrics per security.
    [--out-dir]/backtest_timeseries.csv
        Monthly returns for P/B and P/EconomicBook strategies and SPX benchmark.
    [--out-dir]/performance_summary.csv
        Annualized return, vol, Sharpe, and max drawdown for each strategy.
    [--out-dir]/run_metadata.json
        Backtest configuration, universe mode, failure count.
    [--out-dir]/failures.csv
        Securities that could not be processed.
    [--out-dir]/field_map.json
        Resolved Bloomberg field mnemonic mappings.
    Default --out-dir: outputs_backtest/
    Full path: /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs_backtest/

VERSION: 1.0
LAST UPDATED: 2026-06-05
AUTHOR: Arjun Divecha

DEPENDENCIES:
    - numpy, pandas, blpapi
    - Bloomberg Terminal running on Windows VM (Parallels)
    - ebv_pipeline.py (sibling module)

USAGE:
    python backtest_value_signals.py [--start-year 2015] [--end-year 2025]
                                     [--cheap-frac 0.5] [--rd-life 5]
                                     [--pit-membership-csv <path>]
                                     [--max-assets 80] [--out-dir outputs_backtest]

NOTES:
    - Without pit-membership-csv, uses current RIY membership (survivorship bias).
    - Caches Bloomberg data in [--out-dir]/cache/ for faster re-runs.
    - Signal is lagged by one month in the backtest to prevent lookahead bias.
=============================================================================
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import blpapi
import numpy as np
import pandas as pd

from ebv_pipeline import (
    FieldChoice,
    compute_ebv,
    resolve_field_map,
)

DEFAULT_HOST = "10.211.55.3"
DEFAULT_PORT = 8194


def start_session(host: str, port: int) -> blpapi.Session:
    opts = blpapi.SessionOptions()
    opts.setServerHost(host)
    opts.setServerPort(port)
    s = blpapi.Session(opts)
    if not s.start():
        raise RuntimeError(f"Could not start Bloomberg session at {host}:{port}")
    return s


def open_service(session: blpapi.Session, uri: str) -> blpapi.Service:
    if not session.openService(uri):
        raise RuntimeError(f"Could not open service {uri}")
    return session.getService(uri)


def collect_response(session: blpapi.Session, cid: blpapi.CorrelationId, timeout_ms: int = 15000) -> List[blpapi.Message]:
    msgs: List[blpapi.Message] = []
    while True:
        ev = session.nextEvent(timeout_ms)
        for msg in ev:
            if msg.correlationIds() and cid in msg.correlationIds():
                msgs.append(msg)
        if ev.eventType() == blpapi.Event.RESPONSE:
            break
    return msgs


def parse_member_code_to_equity(member_code: str) -> str:
    # Example input: "AAPL UW" -> "AAPL UW Equity"
    member_code = member_code.strip()
    if not member_code:
        return member_code
    if member_code.endswith(" Equity"):
        return member_code
    return f"{member_code} Equity"


def get_riy_members_current(session: blpapi.Session) -> List[str]:
    svc = open_service(session, "//blp/refdata")
    req = svc.createRequest("ReferenceDataRequest")
    req.getElement("securities").appendValue("RIY Index")
    req.getElement("fields").appendValue("INDX_MEMBERS")

    cid = blpapi.CorrelationId("riy_members")
    session.sendRequest(req, correlationId=cid)
    msgs = collect_response(session, cid)

    members: List[str] = []
    for msg in msgs:
        if not msg.hasElement("securityData"):
            continue
        sd = msg.getElement("securityData")
        if sd.numValues() == 0:
            continue
        sec = sd.getValueAsElement(0)
        if not sec.hasElement("fieldData"):
            continue
        fd = sec.getElement("fieldData")
        if not fd.hasElement("INDX_MEMBERS"):
            continue
        bulk = fd.getElement("INDX_MEMBERS")
        for i in range(bulk.numValues()):
            row = bulk.getValueAsElement(i)
            if row.hasElement("Member Ticker and Exchange Code"):
                code = row.getElementAsString("Member Ticker and Exchange Code")
                members.append(parse_member_code_to_equity(code))

    # Deduplicate
    return sorted(set(members))


def bdh_one_security(
    session: blpapi.Session,
    security: str,
    fields: List[str],
    start: dt.date,
    end: dt.date,
    periodicity: str,
    periodicity_adjustment: Optional[str] = None,
) -> Tuple[pd.DataFrame, List[str]]:
    svc = open_service(session, "//blp/refdata")
    req = svc.createRequest("HistoricalDataRequest")
    req.getElement("securities").appendValue(security)
    for f in fields:
        req.getElement("fields").appendValue(f)
    req.set("startDate", start.strftime("%Y%m%d"))
    req.set("endDate", end.strftime("%Y%m%d"))
    req.set("periodicitySelection", periodicity)
    if periodicity_adjustment:
        req.set("periodicityAdjustment", periodicity_adjustment)

    cid = blpapi.CorrelationId(f"bdh:{security}:{periodicity}")
    session.sendRequest(req, correlationId=cid)
    msgs = collect_response(session, cid)

    errors: List[str] = []
    rows: List[Dict[str, float]] = []

    for msg in msgs:
        if not msg.hasElement("securityData"):
            continue
        sd = msg.getElement("securityData")

        if sd.hasElement("securityError"):
            err = sd.getElement("securityError")
            errors.append(f"securityError:{err}")

        if sd.hasElement("fieldExceptions"):
            fe = sd.getElement("fieldExceptions")
            for i in range(fe.numValues()):
                ex = fe.getValueAsElement(i)
                field_id = ex.getElementAsString("fieldId") if ex.hasElement("fieldId") else "UNKNOWN"
                msg_txt = ""
                if ex.hasElement("errorInfo"):
                    info = ex.getElement("errorInfo")
                    if info.hasElement("message"):
                        msg_txt = info.getElementAsString("message")
                errors.append(f"{field_id}:{msg_txt}")

        if not sd.hasElement("fieldData"):
            continue
        fd = sd.getElement("fieldData")
        for i in range(fd.numValues()):
            e = fd.getValueAsElement(i)
            row: Dict[str, float] = {}
            row["date"] = pd.to_datetime(str(e.getElementValue("date")))
            for f in fields:
                if e.hasElement(f):
                    try:
                        row[f] = float(e.getElementValue(f))
                    except Exception:
                        row[f] = np.nan
                else:
                    row[f] = np.nan
            rows.append(row)

    if not rows:
        return pd.DataFrame(), errors
    df = pd.DataFrame(rows).sort_values("date").set_index("date")
    return df, errors


def sanitize_filename(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)


def load_or_build_security_panel(
    session: blpapi.Session,
    security: str,
    field_map: Dict[str, FieldChoice],
    start: dt.date,
    end: dt.date,
    rd_life: int,
    cache_dir: Path,
    refresh: bool,
) -> Tuple[pd.DataFrame, List[str]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{sanitize_filename(security)}.csv"

    if cache_file.exists() and not refresh:
        df = pd.read_csv(cache_file, parse_dates=["date"]).set_index("date")
        return df, []

    monthly_fields = ["PX_LAST", "CUR_MKT_CAP", "PX_TO_BOOK_RATIO"]
    monthly, errors_m = bdh_one_security(
        session,
        security=security,
        fields=monthly_fields,
        start=start,
        end=end,
        periodicity="MONTHLY",
    )

    f_common = field_map["common_equity"].mnemonic
    f_rep = field_map["repurchase"].mnemonic
    f_iss = field_map["issuance"].mnemonic
    f_rd = field_map["rd"].mnemonic
    f_shares = field_map["shares"].mnemonic

    annual_fields = [f_common, f_rep, f_iss, f_rd, f_shares]
    annual, errors_a = bdh_one_security(
        session,
        security=security,
        fields=annual_fields,
        start=start,
        end=end,
        periodicity="YEARLY",
        periodicity_adjustment="FISCAL",
    )

    if monthly.empty:
        return pd.DataFrame(), errors_m + errors_a

    panel = monthly.copy()
    panel["security"] = security

    # Build annual Economic Book Value then forward-fill onto monthly dates.
    if not annual.empty:
        ebv = compute_ebv(annual, f_common, f_rep, f_iss, f_rd, rd_life=rd_life)
        ebv["SHARES_OUT"] = annual[f_shares].astype(float)
        ebv["ECON_BOOK_PER_SH"] = np.where(ebv["SHARES_OUT"] > 0, ebv["ECON_BOOK_VALUE"] / ebv["SHARES_OUT"], np.nan)

        ebv_month = ebv[["ECON_BOOK_PER_SH", "ECON_BOOK_VALUE", "COMMON_EQUITY", "CUM_NET_BUYBACKS", "RD_CAPITAL_STOCK"]].copy()
        panel = panel.join(ebv_month, how="left")
        panel[["ECON_BOOK_PER_SH", "ECON_BOOK_VALUE", "COMMON_EQUITY", "CUM_NET_BUYBACKS", "RD_CAPITAL_STOCK"]] = (
            panel[["ECON_BOOK_PER_SH", "ECON_BOOK_VALUE", "COMMON_EQUITY", "CUM_NET_BUYBACKS", "RD_CAPITAL_STOCK"]].ffill()
        )
    else:
        panel["ECON_BOOK_PER_SH"] = np.nan
        panel["ECON_BOOK_VALUE"] = np.nan
        panel["COMMON_EQUITY"] = np.nan
        panel["CUM_NET_BUYBACKS"] = np.nan
        panel["RD_CAPITAL_STOCK"] = np.nan

    panel["PX_TO_ECON_BOOK"] = panel["PX_LAST"] / panel["ECON_BOOK_PER_SH"]
    panel["RET_1M"] = panel["PX_LAST"].pct_change()

    panel = panel.reset_index()
    panel.to_csv(cache_file, index=False)
    return panel.set_index("date"), errors_m + errors_a


def build_universe_membership(
    session: blpapi.Session,
    dates: pd.DatetimeIndex,
    pit_membership_csv: Optional[Path],
    max_assets: Optional[int],
) -> Dict[pd.Timestamp, List[str]]:
    membership: Dict[pd.Timestamp, List[str]] = {}

    if pit_membership_csv is not None:
        m = pd.read_csv(pit_membership_csv, parse_dates=["date"])
        if "security" not in m.columns or "date" not in m.columns:
            raise ValueError("pit_membership_csv must contain columns: date, security")
        m["date"] = m["date"].dt.to_period("M").dt.to_timestamp("M")
        grouped = m.groupby("date")["security"].apply(lambda x: sorted(set(x))).to_dict()
        for d in dates:
            membership[d] = grouped.get(d, [])
    else:
        members = get_riy_members_current(session)
        if max_assets is not None:
            members = members[:max_assets]
        for d in dates:
            membership[d] = members

    return membership


def backtest_cap_weight(
    panel: pd.DataFrame,
    membership_map: Dict[pd.Timestamp, List[str]],
    signal_col: str,
    cheap_frac: float,
) -> pd.DataFrame:
    rows: List[Dict[str, float]] = []
    all_dates = sorted(panel["date"].unique())

    for i in range(1, len(all_dates)):
        t_prev = all_dates[i - 1]
        t = all_dates[i]

        universe = set(membership_map.get(pd.Timestamp(t_prev), []))
        if not universe:
            continue

        prev_slice = panel[(panel["date"] == t_prev) & (panel["security"].isin(universe))].copy()
        ret_slice = panel[(panel["date"] == t) & (panel["security"].isin(universe))][["security", "RET_1M"]].copy()

        merged = prev_slice.merge(ret_slice, on="security", how="inner", suffixes=("_prev", ""))

        merged = merged[np.isfinite(merged[signal_col])]
        merged = merged[np.isfinite(merged["CUR_MKT_CAP"])]
        merged = merged[np.isfinite(merged["RET_1M"])]
        merged = merged[merged[signal_col] > 0]
        merged = merged[merged["CUR_MKT_CAP"] > 0]

        if merged.empty:
            continue

        merged = merged.sort_values(signal_col, ascending=True)
        n_pick = max(1, int(np.floor(len(merged) * cheap_frac)))
        sel = merged.head(n_pick).copy()

        weights = sel["CUR_MKT_CAP"] / sel["CUR_MKT_CAP"].sum()
        port_ret = float((weights.values * sel["RET_1M"].values).sum())

        rows.append(
            {
                "date": pd.Timestamp(t),
                "ret": port_ret,
                "n_universe": float(len(merged)),
                "n_selected": float(len(sel)),
                "avg_signal": float(sel[signal_col].mean()),
            }
        )

    out = pd.DataFrame(rows).sort_values("date")
    if out.empty:
        return out
    out["cum_return"] = (1.0 + out["ret"]).cumprod() - 1.0
    return out


def benchmark_spx(session: blpapi.Session, start: dt.date, end: dt.date) -> pd.DataFrame:
    spx, errs = bdh_one_security(
        session,
        security="SPX Index",
        fields=["PX_LAST"],
        start=start,
        end=end,
        periodicity="MONTHLY",
    )
    if spx.empty:
        raise RuntimeError(f"No SPX data. Errors: {errs}")
    out = spx.reset_index().rename(columns={"PX_LAST": "spx_px"})
    out["spx_ret"] = out["spx_px"].pct_change()
    out["spx_cum_return"] = (1.0 + out["spx_ret"].fillna(0.0)).cumprod() - 1.0
    return out


def summarize_perf(series: pd.DataFrame, ret_col: str, label: str) -> Dict[str, float]:
    r = series[ret_col].dropna()
    if r.empty:
        return {"strategy": label, "ann_return": np.nan, "ann_vol": np.nan, "sharpe": np.nan, "max_dd": np.nan}
    ann_ret = float((1 + r.mean()) ** 12 - 1)
    ann_vol = float(r.std(ddof=1) * np.sqrt(12)) if len(r) > 1 else np.nan
    sharpe = float(ann_ret / ann_vol) if ann_vol and ann_vol > 0 else np.nan

    wealth = (1 + r).cumprod()
    peak = wealth.cummax()
    dd = wealth / peak - 1
    max_dd = float(dd.min()) if not dd.empty else np.nan

    return {
        "strategy": label,
        "ann_return": ann_ret,
        "ann_vol": ann_vol,
        "sharpe": sharpe,
        "max_dd": max_dd,
    }


def run(args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "cache"

    start = dt.date(args.start_year, 1, 1)
    end = dt.date(args.end_year, 12, 31)

    session = start_session(args.host, args.port)
    try:
        field_map = resolve_field_map(session)

        # Force shares field to a stable preferred list if resolver picked an odd field.
        if field_map["shares"].mnemonic not in {"BS_SH_OUT", "EQY_SH_OUT", "IS_AVG_NUM_SH_FOR_EPS"}:
            field_map["shares"] = FieldChoice(
                concept="shares",
                mnemonic="BS_SH_OUT",
                description="Shares Outstanding",
                source="forced_default",
            )

        print("Resolved fields:")
        for k, v in field_map.items():
            print(f"  {k:>14}: {v.mnemonic} ({v.source})")

        dates = pd.date_range(start, end, freq="ME")
        pit_csv = Path(args.pit_membership_csv) if args.pit_membership_csv else None
        membership_map = build_universe_membership(session, dates, pit_csv, args.max_assets)

        # Build universe set from membership map
        universe = sorted({sec for secs in membership_map.values() for sec in secs})
        if args.max_assets is not None and pit_csv is not None:
            universe = universe[: args.max_assets]

        print(f"Universe securities to process: {len(universe)}")

        panels: List[pd.DataFrame] = []
        failures: List[Dict[str, str]] = []

        for idx, sec in enumerate(universe, start=1):
            try:
                p, errs = load_or_build_security_panel(
                    session,
                    security=sec,
                    field_map=field_map,
                    start=start,
                    end=end,
                    rd_life=args.rd_life,
                    cache_dir=cache_dir,
                    refresh=args.refresh_cache,
                )
                if p.empty:
                    failures.append({"security": sec, "error": "empty_panel"})
                else:
                    panels.append(p.reset_index())
                if idx % 50 == 0:
                    print(f"Processed {idx}/{len(universe)}")
                if errs and args.verbose_errors:
                    print(f"WARN {sec}: {' | '.join(errs[:3])}")
            except Exception as exc:
                failures.append({"security": sec, "error": str(exc)})

        if not panels:
            raise RuntimeError("No security panels were built.")

        panel = pd.concat(panels, ignore_index=True)
        panel = panel.sort_values(["date", "security"]).reset_index(drop=True)
        panel.to_csv(out_dir / "security_panel.csv", index=False)
        pd.DataFrame(failures).to_csv(out_dir / "failures.csv", index=False)

        # Backtests (signals are lagged by one month in backtest function)
        bt_pb = backtest_cap_weight(panel, membership_map, signal_col="PX_TO_BOOK_RATIO", cheap_frac=args.cheap_frac)
        bt_eb = backtest_cap_weight(panel, membership_map, signal_col="PX_TO_ECON_BOOK", cheap_frac=args.cheap_frac)

        spx = benchmark_spx(session, start, end)

        merged = spx[["date", "spx_ret", "spx_cum_return"]].merge(
            bt_pb[["date", "ret", "cum_return"]].rename(columns={"ret": "pb_ret", "cum_return": "pb_cum_return"}),
            on="date",
            how="left",
        ).merge(
            bt_eb[["date", "ret", "cum_return"]].rename(columns={"ret": "eb_ret", "cum_return": "eb_cum_return"}),
            on="date",
            how="left",
        )

        merged.to_csv(out_dir / "backtest_timeseries.csv", index=False)

        perf = pd.DataFrame(
            [
                summarize_perf(merged, "pb_ret", "Cheap 50% by P/B (cap-weight)"),
                summarize_perf(merged, "eb_ret", "Cheap 50% by P/EconomicBook (cap-weight)"),
                summarize_perf(merged.rename(columns={"spx_ret": "ret"}), "ret", "SPX Index"),
            ]
        )
        perf.to_csv(out_dir / "performance_summary.csv", index=False)

        with (out_dir / "field_map.json").open("w") as f:
            json.dump({k: {"mnemonic": v.mnemonic, "description": v.description, "source": v.source} for k, v in field_map.items()}, f, indent=2)

        meta = {
            "start_year": args.start_year,
            "end_year": args.end_year,
            "cheap_frac": args.cheap_frac,
            "rd_life": args.rd_life,
            "universe_mode": "pit_csv" if pit_csv else "current_riy_snapshot",
            "pit_membership_csv": str(pit_csv) if pit_csv else "",
            "universe_size": len(universe),
            "failures": len(failures),
            "note": "If universe_mode=current_riy_snapshot, backtest has survivorship bias.",
        }
        with (out_dir / "run_metadata.json").open("w") as f:
            json.dump(meta, f, indent=2)

        print("\nPerformance summary:")
        print(perf.to_string(index=False))
        print(f"\nOutputs: {out_dir}")

    finally:
        session.stop()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cap-weighted backtest: cheap half by P/B vs P/EconomicBook vs SPX")
    p.add_argument("--start-year", type=int, default=2015)
    p.add_argument("--end-year", type=int, default=2025)
    p.add_argument("--rd-life", type=int, default=5)
    p.add_argument("--cheap-frac", type=float, default=0.5)
    p.add_argument("--pit-membership-csv", type=str, default="")
    p.add_argument("--max-assets", type=int, default=80, help="For testing speed; omit for full universe")
    p.add_argument("--host", type=str, default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--out-dir", type=str, default="outputs_backtest")
    p.add_argument("--refresh-cache", action="store_true")
    p.add_argument("--verbose-errors", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    run(parse_args())
