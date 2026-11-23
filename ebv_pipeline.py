"""
=============================================================================
SCRIPT NAME: ebv_pipeline.py
=============================================================================

DESCRIPTION:
    Economic Book Value (EBV) computation pipeline using Bloomberg data.
    Discovers Bloomberg fields via API search, fetches annual financial data
    (common equity, repurchases, issuance, R&D, shares outstanding), computes
    economic book value per share (GAAP book + cumulative net buybacks +
    R&D capital stock), and produces PB ratio comparisons against Bloomberg's
    standard P/B.

INPUT FILES:
    None (data is fetched live from Bloomberg Terminal API via blpapi).

OUTPUT FILES:
    [--out-dir]/ebv_panel.csv
        Panel with annual financial data and computed EBV metrics per security.
    [--out-dir]/ebv_ratio_compare.csv
        Comparison of Bloomberg P/B and P/EconomicBook across securities.
    [--out-dir]/field_map.json
        Resolved Bloomberg field mnemonic mappings for each concept.
    [--out-dir]/failures.csv
        List of securities that failed data retrieval.
    Default --out-dir: outputs/
    Full path: /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs/

VERSION: 1.0
LAST UPDATED: 2026-06-05
AUTHOR: Arjun Divecha

DEPENDENCIES:
    - numpy, pandas, blpapi
    - Bloomberg Terminal running on Windows VM (Parallels)

USAGE:
    python ebv_pipeline.py --securities "AAPL US Equity,MSFT US Equity,GOOGL US Equity"
                           --start-year 2010 --end-year 2025 --rd-life 5
                           --out-dir outputs

NOTES:
    - Requires Bloomberg Terminal to be logged in on the Parallels Windows VM.
    - Bloomberg session host/port configurable via --host and --port.
    - R&D capital stock computed with declining-balance amortization over rd-life years.
=============================================================================
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import blpapi
import numpy as np
import pandas as pd


DEFAULT_HOST = "10.211.55.3"
DEFAULT_PORT = 8194


@dataclass
class FieldHit:
    mnemonic: str
    description: str
    categories: List[str]


@dataclass
class FieldChoice:
    concept: str
    mnemonic: str
    description: str
    source: str


def start_session(host: str, port: int) -> blpapi.Session:
    opts = blpapi.SessionOptions()
    opts.setServerHost(host)
    opts.setServerPort(port)
    session = blpapi.Session(opts)
    if not session.start():
        raise RuntimeError(f"Failed to start Bloomberg session at {host}:{port}")
    return session


def open_service(session: blpapi.Session, uri: str) -> blpapi.Service:
    if not session.openService(uri):
        raise RuntimeError(f"Failed to open service {uri}")
    return session.getService(uri)


def collect_events(session: blpapi.Session, correlation_id: blpapi.CorrelationId, timeout_ms: int = 10000) -> List[blpapi.Message]:
    messages: List[blpapi.Message] = []
    while True:
        ev = session.nextEvent(timeout_ms)
        for msg in ev:
            if msg.correlationIds() and correlation_id in msg.correlationIds():
                messages.append(msg)
        if ev.eventType() == blpapi.Event.RESPONSE:
            break
    return messages


def field_search(session: blpapi.Session, query: str) -> List[FieldHit]:
    svc = open_service(session, "//blp/apiflds")
    req = svc.createRequest("FieldSearchRequest")
    req.set("searchSpec", query)

    cid = blpapi.CorrelationId(f"search:{query}")
    session.sendRequest(req, correlationId=cid)
    msgs = collect_events(session, cid)

    out: Dict[str, FieldHit] = {}
    for msg in msgs:
        if not msg.hasElement("fieldData"):
            continue
        fd = msg.getElement("fieldData")
        for i in range(fd.numValues()):
            row = fd.getValueAsElement(i)
            if not row.hasElement("fieldInfo"):
                continue
            fi = row.getElement("fieldInfo")
            mnemonic = fi.getElementAsString("mnemonic") if fi.hasElement("mnemonic") else ""
            if not mnemonic:
                continue
            description = fi.getElementAsString("description") if fi.hasElement("description") else ""
            cats: List[str] = []
            if fi.hasElement("categoryName"):
                cat_el = fi.getElement("categoryName")
                for j in range(cat_el.numValues()):
                    cats.append(cat_el.getValueAsString(j))
            out[mnemonic] = FieldHit(mnemonic=mnemonic, description=description, categories=cats)

    return list(out.values())


def pick_field(
    hits: List[FieldHit],
    preferred_mnemonics: List[str],
    must_tokens: List[str],
    avoid_tokens: Optional[List[str]] = None,
) -> Optional[FieldHit]:
    avoid_tokens = avoid_tokens or []

    hit_map = {h.mnemonic: h for h in hits}
    for m in preferred_mnemonics:
        if m in hit_map:
            return hit_map[m]

    def score(hit: FieldHit) -> int:
        text = f"{hit.description} {' '.join(hit.categories)} {hit.mnemonic}".lower()
        s = 0
        for tok in must_tokens:
            if tok.lower() in text:
                s += 3
        for tok in avoid_tokens:
            if tok.lower() in text:
                s -= 4
        if hit.mnemonic.startswith(("BS_", "IS_", "CF_")):
            s += 2
        return s

    if not hits:
        return None
    ranked = sorted(hits, key=score, reverse=True)
    if score(ranked[0]) <= 0:
        return None
    return ranked[0]


def bdh(
    session: blpapi.Session,
    security: str,
    fields: List[str],
    start_date: dt.date,
    end_date: dt.date,
    periodicity: str = "YEARLY",
    periodicity_adjustment: str = "FISCAL",
) -> Tuple[pd.DataFrame, List[str]]:
    svc = open_service(session, "//blp/refdata")
    req = svc.createRequest("HistoricalDataRequest")
    req.getElement("securities").appendValue(security)
    for f in fields:
        req.getElement("fields").appendValue(f)
    req.set("startDate", start_date.strftime("%Y%m%d"))
    req.set("endDate", end_date.strftime("%Y%m%d"))
    req.set("periodicitySelection", periodicity)
    req.set("periodicityAdjustment", periodicity_adjustment)

    cid = blpapi.CorrelationId(f"bdh:{security}")
    session.sendRequest(req, correlationId=cid)
    msgs = collect_events(session, cid)

    field_errors: List[str] = []
    rows: List[Dict[str, float]] = []
    for msg in msgs:
        if not msg.hasElement("securityData"):
            continue
        sd = msg.getElement("securityData")

        if sd.hasElement("fieldExceptions"):
            fe = sd.getElement("fieldExceptions")
            for i in range(fe.numValues()):
                ex = fe.getValueAsElement(i)
                field_id = ex.getElementAsString("fieldId") if ex.hasElement("fieldId") else "UNKNOWN"
                info = ex.getElement("errorInfo") if ex.hasElement("errorInfo") else None
                detail = info.getElementAsString("message") if info and info.hasElement("message") else ""
                field_errors.append(f"{field_id}: {detail}")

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
        return pd.DataFrame(), field_errors

    df = pd.DataFrame(rows).sort_values("date").set_index("date")
    return df, field_errors


def bdp(session: blpapi.Session, security: str, fields: List[str]) -> Dict[str, float]:
    svc = open_service(session, "//blp/refdata")
    req = svc.createRequest("ReferenceDataRequest")
    req.getElement("securities").appendValue(security)
    for f in fields:
        req.getElement("fields").appendValue(f)

    cid = blpapi.CorrelationId(f"bdp:{security}")
    session.sendRequest(req, correlationId=cid)
    msgs = collect_events(session, cid)

    out: Dict[str, float] = {f: np.nan for f in fields}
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
        for f in fields:
            if fd.hasElement(f):
                try:
                    out[f] = float(fd.getElementValue(f))
                except Exception:
                    out[f] = np.nan
    return out


def rd_capital_stock(rd_series: pd.Series, rd_life: int) -> pd.Series:
    rd = rd_series.fillna(0.0).astype(float)
    weights = np.array([(1.0 - k / rd_life) for k in range(rd_life)], dtype=float)
    out = pd.Series(index=rd.index, dtype=float)

    for idx in range(len(rd)):
        v = 0.0
        for k in range(rd_life):
            j = idx - k
            if j < 0:
                break
            v += rd.iloc[j] * weights[k]
        out.iloc[idx] = v
    return out


def compute_ebv(df: pd.DataFrame, f_common: str, f_rep: str, f_iss: str, f_rd: str,
                config: EBVConfig, f_goodwill: str = None, f_intang: str = None, f_div: str = None) -> pd.DataFrame:
    """Compute Economic Book Value with configurable variants."""
    out = df.copy()

    # Buyback/issuance normalization
    rep = out[f_rep].astype(float)
    iss = out[f_iss].astype(float)
    out["REP_PURCHASE_POS"] = np.where(rep < 0, -rep, rep)
    out["ISS_SALE_POS"] = np.where(iss < 0, -iss, iss)

    if config.include_buybacks:
        out["NET_BUYBACKS"] = out["REP_PURCHASE_POS"] - out["ISS_SALE_POS"]
        out["CUM_NET_BUYBACKS"] = out["NET_BUYBACKS"].cumsum()
    else:
        out["NET_BUYBACKS"] = 0.0
        out["CUM_NET_BUYBACKS"] = 0.0

    # Dividends adjustment
    if config.adjust_for_dividends and f_div is not None:
        div = out[f_div].astype(float).fillna(0.0)
        out["DIVIDENDS"] = div
        out["NET_PAYOUT"] = out["NET_BUYBACKS"] + out["DIVIDENDS"]
        out["CUM_NET_PAYOUT"] = out["NET_PAYOUT"].cumsum()
    else:
        out["DIVIDENDS"] = 0.0
        out["NET_PAYOUT"] = out["NET_BUYBACKS"]
        out["CUM_NET_PAYOUT"] = out["CUM_NET_BUYBACKS"]

    # R&D capital stock with optional amortization method
    out["RD"] = out[f_rd].astype(float).fillna(0.0)
    out["RD_CAPITAL_STOCK"] = rd_capital_stock(
        out["RD"],
        rd_life=config.rd_life,
        amortization_method=config.amortization_method,
        declining_balance_rate=config.declining_balance_rate
    )

    # Intangibles adjustment (goodwill subtraction)
    if config.include_intangibles_adjustment and f_goodwill is not None:
        goodwill = out[f_goodwill].astype(float).fillna(0.0)
        intang = out[f_intang].astype(float).fillna(0.0) if f_intang else 0.0
        out["GOODWILL"] = goodwill
        out["ACQUIRED_INTANGIBLES"] = intang

        if config.intangibles_subtract_method == "goodwill_only":
            out["INTANGIBLES_ADJUSTMENT"] = goodwill
        else:  # "full"
            out["INTANGIBLES_ADJUSTMENT"] = goodwill + intang
    else:
        out["GOODWILL"] = 0.0
        out["ACQUIRED_INTANGIBLES"] = 0.0
        out["INTANGIBLES_ADJUSTMENT"] = 0.0

    # Core EBV calculation
    out["COMMON_EQUITY"] = out[f_common].astype(float)
    out["ECON_BOOK_VALUE"] = (
        out["COMMON_EQUITY"]
        + out["CUM_NET_PAYOUT"]
        + out["RD_CAPITAL_STOCK"]
        - out["INTANGIBLES_ADJUSTMENT"]
    )

    # Add quality flags
    out["q_missing_equity"] = np.where(out["COMMON_EQUITY"].isna(), 1, 0).astype(int)
    out["q_missing_rd"] = np.where(out["RD"] == 0.0, 1, 0).astype(int)  # Treat zero as missing flag for R&D-intensive firms

    return out


def resolve_field_map(session: blpapi.Session) -> Dict[str, FieldChoice]:
    specs = {
        "common_equity": {
            "query": "total common equity",
            "preferred": ["TOT_COMMON_EQY"],
            "must": ["common", "equity"],
            "avoid": ["return", "ratio"],
        },
        "repurchase": {
            "query": "purchase of common stock",
            "preferred": ["CF_PURCHSE_OF_COMMN_STOCK", "CF_PURCHSE_OF_TREASRY_STOCK"],
            "must": ["purchase", "stock"],
            "avoid": ["ratio", "median"],
        },
        "issuance": {
            "query": "issuance of common stock",
            "preferred": ["CF_ISSUE_COM_STOCK"],
            "must": ["issuance", "stock"],
            "avoid": ["ratio", "median"],
        },
        "rd": {
            "query": "R&D expense",
            "preferred": ["IS_RD_EXPEND", "IS_RESEARCH_AND_DEVELOPMENT"],
            "must": ["r&d", "expense"],
            "avoid": ["ratio", "median", "sum"],
        },
        "shares": {
            "query": "shares outstanding",
            "preferred": ["BS_SH_OUT", "EQY_SH_OUT", "IS_AVG_NUM_SH_FOR_EPS"],
            "must": ["shares", "outstanding"],
            "avoid": ["diluted", "ratio"],
        },
    }

    out: Dict[str, FieldChoice] = {}
    for concept, cfg in specs.items():
        hits = field_search(session, cfg["query"])
        pick = pick_field(
            hits,
            preferred_mnemonics=cfg["preferred"],
            must_tokens=cfg["must"],
            avoid_tokens=cfg["avoid"],
        )
        if pick is None:
            raise RuntimeError(f"Could not resolve field for concept={concept} query={cfg['query']}")
        source = "preferred" if pick.mnemonic in cfg["preferred"] else "search"
        out[concept] = FieldChoice(concept=concept, mnemonic=pick.mnemonic, description=pick.description, source=source)
    return out


def validate_fields_for_security(
    session: blpapi.Session,
    security: str,
    field_map: Dict[str, FieldChoice],
    start_year: int,
    end_year: int,
) -> Tuple[pd.DataFrame, List[str]]:
    fields = [field_map[k].mnemonic for k in ["common_equity", "repurchase", "issuance", "rd", "shares"]]
    raw, errors = bdh(
        session,
        security=security,
        fields=fields,
        start_date=dt.date(start_year, 1, 1),
        end_date=dt.date(end_year, 12, 31),
        periodicity="YEARLY",
        periodicity_adjustment="FISCAL",
    )
    return raw, errors


def compute_asset_result(
    session: blpapi.Session,
    security: str,
    field_map: Dict[str, FieldChoice],
    start_year: int,
    end_year: int,
    rd_life: int,
) -> Tuple[pd.DataFrame, Dict[str, float], List[str]]:
    raw, errors = validate_fields_for_security(session, security, field_map, start_year, end_year)
    if raw.empty:
        raise RuntimeError(f"No historical data returned for {security}")

    f_common = field_map["common_equity"].mnemonic
    f_rep = field_map["repurchase"].mnemonic
    f_iss = field_map["issuance"].mnemonic
    f_rd = field_map["rd"].mnemonic
    f_shares = field_map["shares"].mnemonic

    ebv = compute_ebv(raw, f_common, f_rep, f_iss, f_rd, rd_life=rd_life)
    ebv["SHARES_OUT"] = ebv[f_shares].astype(float)
    ebv["ECON_BOOK_PER_SH"] = np.where(ebv["SHARES_OUT"] > 0, ebv["ECON_BOOK_VALUE"] / ebv["SHARES_OUT"], np.nan)

    ref = bdp(session, security, ["PX_LAST", "PX_TO_BOOK_RATIO", "BOOK_VAL_PER_SH"])
    latest = ebv.iloc[-1]
    px_last = ref.get("PX_LAST", np.nan)
    econ_book_per_sh = latest.get("ECON_BOOK_PER_SH", np.nan)
    px_to_econ_book = px_last / econ_book_per_sh if pd.notna(px_last) and pd.notna(econ_book_per_sh) and econ_book_per_sh != 0 else np.nan

    summary = {
        "security": security,
        "asof_fiscal_date": ebv.index[-1].date().isoformat(),
        "px_last": px_last,
        "px_to_book_bbg": ref.get("PX_TO_BOOK_RATIO", np.nan),
        "book_val_per_sh_bbg": ref.get("BOOK_VAL_PER_SH", np.nan),
        "econ_book_per_sh": econ_book_per_sh,
        "px_to_econ_book": px_to_econ_book,
        "econ_book_value": latest.get("ECON_BOOK_VALUE", np.nan),
        "common_equity": latest.get("COMMON_EQUITY", np.nan),
        "cum_net_buybacks": latest.get("CUM_NET_BUYBACKS", np.nan),
        "rd_capital_stock": latest.get("RD_CAPITAL_STOCK", np.nan),
        "row_count": float(len(ebv)),
        "field_errors": " | ".join(errors) if errors else "",
    }
    return ebv, summary, errors


def run_pipeline(
    securities: List[str],
    start_year: int,
    end_year: int,
    config: EBVConfig,
    host: str,
    port: int,
    out_dir: Path,
) -> None:
    """Run EBV pipeline with customizable configuration."""
    out_dir.mkdir(parents=True, exist_ok=True)

    session = start_session(host, port)
    try:
        field_map = resolve_field_map(session, config)

        summaries: List[Dict[str, float]] = []
        panel_rows: List[pd.DataFrame] = []
        failures: List[Dict[str, str]] = []

        print(f"EBV Configuration: rd_life={config.rd_life}, amort={config.amortization_method}")
        print(f"  include_buybacks={config.include_buybacks}, adj_dividends={config.adjust_for_dividends}")
        print(f"  intangibles_adj={config.include_intangibles_adjustment}")

        for sec in securities:
            try:
                ebv, summary, _ = compute_asset_result(
                    session,
                    security=sec,
                    field_map=field_map,
                    start_year=start_year,
                    end_year=end_year,
                    config=config,
                )
                sec_panel = ebv.reset_index().copy()
                sec_panel.insert(0, "security", sec)
                panel_rows.append(sec_panel)
                summaries.append(summary)
                print(
                    f"OK {sec}: PB={summary['px_to_book_bbg']:.3f} | "
                    f"P/EconB={summary['px_to_econ_book']:.3f} | "
                    f"EconBookPS={summary['econ_book_per_sh']:.3f}"
                )
            except Exception as exc:
                failures.append({"security": sec, "error": str(exc)})
                print(f"FAIL {sec}: {exc}")

        if panel_rows:
            panel = pd.concat(panel_rows, ignore_index=True)
            panel.to_csv(out_dir / "ebv_panel.csv", index=False)
        else:
            panel = pd.DataFrame()

        summary_df = pd.DataFrame(summaries)
        summary_df.to_csv(out_dir / "ebv_ratio_compare.csv", index=False)

        with (out_dir / "field_map.json").open("w") as f:
            json.dump({k: asdict(v) for k, v in field_map.items()}, f, indent=2)

        pd.DataFrame(failures).to_csv(out_dir / "failures.csv", index=False)

        # Write run metadata
        meta = {
            "start_year": start_year,
            "end_year": end_year,
            "config": asdict(config),
            "securities_processed": len(summaries),
            "failures": len(failures),
            "timestamp": dt.datetime.utcnow().isoformat() + "Z",
        }
        with (out_dir / "run_metadata.json").open("w") as f:
            json.dump(meta, f, indent=2)

        # Write diagnostics summary if panel exists
        if not panel.empty:
            diag = _create_diagnostics_summary(panel)
            with (out_dir / "diagnostics.json").open("w") as f:
                json.dump(diag, f, indent=2)
            print(f"Diagnostics written to: {out_dir / 'diagnostics.json'}")

        print("\nField map:")
        for k, v in field_map.items():
            print(f"  {k:>14}: {v.mnemonic} ({v.source}) - {v.description}")

        if not summary_df.empty:
            cols = ["security", "px_last", "px_to_book_bbg", "econ_book_per_sh", "px_to_econ_book", "asof_fiscal_date"]
            print("\nComparison sample:")
            print(summary_df[cols].to_string(index=False))

        print(f"\nOutputs written to: {out_dir}")
    finally:
        session.stop()


def _create_diagnostics_summary(panel: pd.DataFrame) -> Dict:
    """Create diagnostics summary from panel data."""
    out = {
        "panel_stats": {
            "total_rows": int(len(panel)),
            "unique_securities": int(panel["security"].nunique()),
        },
    }

    # Coverage stats per component
    for col in ["COMMON_EQUITY", "RD", "ECON_BOOK_VALUE"]:
        if col in panel.columns:
            out["coverage"] = out.get("coverage", {})
            non_null_count = panel[col].notna().sum()
            out["coverage"][col] = float(non_null_count / len(panel))

    # Negative book stats
    if "ECON_BOOK_VALUE" in panel.columns:
        neg_mask = panel["ECON_BOOK_VALUE"] < 0
        out["negative_book_stats"] = {
            "count": int(neg_mask.sum()),
            "percentage": float(neg_mask.sum() / len(panel)) if len(panel) > 0 else 0.0,
        }

    # Quality flags
    flag_cols = [c for c in panel.columns if c.startswith("q_")]
    if flag_cols:
        out["quality_flags"] = {col: int(panel[col].sum()) for col in flag_cols}

    return out


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Economic Book Value pipeline with Bloomberg field discovery and PB comparison")
    p.add_argument("--securities", type=str, default="AAPL US Equity,MSFT US Equity,GOOGL US Equity")
    p.add_argument("--start-year", type=int, default=2010)
    p.add_argument("--end-year", type=int, default=2025)
    p.add_argument("--rd-life", type=int, default=5, help="R&D capitalization life in years")
    p.add_argument("--amortization-method", type=str, default="straight_line",
                   choices=["straight_line", "declining_balance"], help="R&D amortization method")
    p.add_argument("--declining-balance-rate", type=float, default=2.0,
                   help="Declining balance rate (2.0=200%DB)")
    p.add_argument("--no-buybacks", action="store_true", help="Exclude buyback adjustment")
    p.add_argument("--adjust-dividends", action="store_true", help="Include dividends in net payout")
    p.add_argument("--intangibles-adj", action="store_true", help="Subtract goodwill/intangibles from EBV")
    p.add_argument("--intangibles-method", type=str, default="full",
                   choices=["full", "goodwill_only"], help="Intangibles adjustment method")
    p.add_argument("--host", type=str, default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--out-dir", type=str, default="outputs")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    securities = [s.strip() for s in args.securities.split(",") if s.strip()]
    run_pipeline(
        securities=securities,
        start_year=args.start_year,
        end_year=args.end_year,
        rd_life=args.rd_life,
        host=args.host,
        port=args.port,
        out_dir=Path(args.out_dir),
    )
