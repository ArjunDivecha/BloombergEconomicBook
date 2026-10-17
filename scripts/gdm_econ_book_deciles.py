"""
=============================================================================
SCRIPT NAME: gdm_econ_book_deciles.py
=============================================================================

PURPOSE:
    Decile analysis of economic book to market value on the Global Data Mart's point-in-time
    economic book build (v2.1, frozen vintage ending 2026-06-30). Arjun, 2026-10-16: "run a decile
    analysis on this [the 10-year economic book divided by market value] and also on spot economic
    book/price". This is the clean, lag-correct re-run this project's ARJUN.md calls P0: the old
    Bloomberg backtest used fundamentals with no reporting lag; GDM's panel uses each filing only
    from the month after it was available.

    Signals (each higher = cheaper; a stock needs a positive value to be ranked):
      ebv_w10_real_to_mkt  Shiller version: the 10-year window with each year restated in today's
                        dollars by US CPI (economic book v2.2)
      ebv_w10_to_mkt    10-year economic book / market value: common equity + net buybacks and
                        dividends over the trailing 10 fiscal years + capitalised R&D
      ebv_to_mkt        spot economic book / market value: the same with every payout year on file
                        (record length differs by company)
      fresh_ebv_to_mkt  spot economic book from the latest filing, annual or quarterly
      book_to_mkt       plain GAAP common equity / market value (the reference everyone knows)

    Universes (Russell 3000 point-in-time members with a price and positive market cap, one share
    class per company, built by the Growth project's tested panel code):
      exfin   excluding Financial, Funds and Government sectors (main)
      all     every sector
    Each month, every ranked signal is percentile-ranked within the universe; decile =
    ceil(10 x pct), D10 = cheapest. Portfolios formed at each month end 2000-01..2026-05 and held
    one month (returns 2000-02..2026-06; the vintage is survivorship-complete only from 2000), gross, equal- and cap-weighted. The benchmark is the whole
    universe with the same weighting, ranked or not, so all four signals face the same benchmark.
    Excess = portfolio minus benchmark, % a year = 12 x mean monthly difference. Delisting returns
    follow the Growth panel: -30% for bankrupt / liquidated / other performance delistings, 0 for
    acquisitions. No costs or turnover penalties.

INPUT FILES (resolved through gdm.dataset, absolute paths at 2026-10-16):
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/econ_book/econ_book_monthly.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/vintages/2026-06-30/membership.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/vintages/2026-06-30/ (research vintage DuckDB: prices, daily_total_returns)
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/free_fields/CUR_MKT_CAP.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/ref_fields/security_reference.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/research_extras/delisting_outcomes.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/edgar/data/security_cik_map.parquet
    (the last six via /Users/arjundivecha/Dropbox/AAA Backup/A Working/Growth Strategy Research/src/growth/panel.py)

OUTPUT FILES (RUN = /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/runs/<timestamp>_gdm_econ_book_deciles):
    RUN/panel.parquet     per stock-month: universe flags, mcap, ret_next, each signal's pct and decile
    RUN/series.parquet    monthly returns: universe x signal x weight x bucket (D1..D10, top20, D10-D1)
    RUN/stats.parquet     per cell and period: excess % a year, t-stat, CAGR, years ahead, worst year
    RUN/yearly.parquet    calendar-year excess per cell
    RUN/ic.parquet        monthly rank IC of each signal against next-month return
    RUN/coverage.parquet  share of universe stock-months each signal ranks, by year
    RUN/signal_corr.parquet  mean monthly cross-sectional rank correlation between signals
    RUN/results.xlsx      the tables above
    RUN/charts.pdf        decile bars, cumulative relative return of D10 / D1 / D10-D1, yearly excess
    RUN/summary.json      headline numbers
    RUN/run.log           log (tee'd by the caller)

VERSION: 1.1   LAST UPDATED: 2026-10-16 (v1.1: adds the inflation-adjusted Shiller signal ebv_w10_real_to_mkt, economic book v2.2)   AUTHOR: Claude (for Arjun Divecha)
DEPENDENCIES: pandas, numpy, pyarrow, duckdb, matplotlib, openpyxl (the Growth project's .venv)
USAGE:
    "/Users/arjundivecha/Dropbox/AAA Backup/A Working/Growth Strategy Research/.venv/bin/python" \
        gdm_econ_book_deciles.py --run "<RUN>" 2>&1 | tee "<RUN>/run.log"
=============================================================================
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, "/Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart")
sys.path.insert(0, "/Users/arjundivecha/Dropbox/AAA Backup/A Working/Growth Strategy Research/src")
from gdm import dataset  # noqa: E402
from growth.panel import build_panel  # noqa: E402
from growth.universe import EXCLUDED_SECTORS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
log = logging.getLogger("econ_book_deciles")

FORM_START, FORM_END = "2000-01", "2026-05"  # vintage survivorship-complete from 2000-01-01
SIGNALS = {
    "ebv_w10_real_to_mkt": "Shiller (10-year, inflation-adjusted) economic book / market value",
    "ebv_w10_to_mkt": "10-year economic book / market value",
    "ebv_to_mkt": "Spot economic book / market value (all payout years on file)",
    "fresh_ebv_to_mkt": "Spot economic book from the latest filing (annual or quarterly) / market value",
    "book_to_mkt": "Plain GAAP book / market value (reference)",
}
SHORT = {"ebv_w10_real_to_mkt": "Shiller (10-yr real) econ book/mkt", "ebv_w10_to_mkt": "10-yr econ book/mkt", "ebv_to_mkt": "spot econ book/mkt",
         "fresh_ebv_to_mkt": "spot econ book/mkt, latest filing", "book_to_mkt": "plain book/mkt"}
UNIVERSES = {"exfin": "Russell 3000 ex financials", "all": "Russell 3000, all sectors"}
W_LABEL = {"ew": "equal-weighted", "vw": "cap-weighted"}
PERIODS = {
    "Full 2000-2026": ("2000-02", "2026-06"),
    "2000-2007": ("2000-02", "2007-12"),
    "2008-2016": ("2008-01", "2016-12"),
    "2017-2026": ("2017-01", "2026-06"),
    "5y to 2026-06": ("2021-07", "2026-06"),
    "3y to 2026-06": ("2023-07", "2026-06"),
    "1y to 2026-06": ("2025-07", "2026-06"),
}
BUCKETS = [f"D{i}" for i in range(1, 11)] + ["top20", "D10-D1"]


def atomic_parquet(df: pd.DataFrame, run: Path, name: str) -> None:
    tmp = run / f"{name}.parquet.tmp"
    df.to_parquet(tmp, index=False)
    os.replace(tmp, run / f"{name}.parquet")
    log.info("wrote %s %s", name, df.shape)


def load_panel(run: Path) -> pd.DataFrame:
    p = build_panel(FORM_START, FORM_END, open_holdout=True)
    p = p[p["in_base"] & p["ret_next"].notna()].copy()
    eb = pd.read_parquet(dataset("equities.econ_book_monthly", start="2000-01-01", end="2026-06-30"), columns=["security", "month_end"] + list(SIGNALS))
    eb["month"] = pd.to_datetime(eb["month_end"]).dt.to_period("M")
    eb = eb[eb.month >= pd.Period(FORM_START, "M")]
    p = p.merge(eb.drop(columns="month_end"), on=["security", "month"], how="left")
    p["u_all"] = True
    p["u_exfin"] = ~p["sector"].isin(EXCLUDED_SECTORS)
    p["mcap_w"] = p["mcap"].where(p["mcap"] > 0, 0.0).fillna(0.0)
    keep = ["security", "month", "sector", "mcap", "mcap_w", "ret_next", "ret_src", "u_all", "u_exfin"] + list(SIGNALS)
    p = p[keep].reset_index(drop=True)
    log.info("panel: %d stock-months, %d securities, %s..%s; ret_src %s", len(p), p.security.nunique(),
             p.month.min(), p.month.max(), p.ret_src.value_counts().to_dict())
    return p


def rank_signals(p: pd.DataFrame) -> pd.DataFrame:
    for u in UNIVERSES:
        um = p[f"u_{u}"]
        for s in SIGNALS:
            ok = um & p[s].notna() & np.isfinite(p[s]) & (p[s] > 0)
            pct = pd.Series(np.nan, index=p.index)
            pct[ok] = p.loc[ok].groupby("month")[s].rank(pct=True, method="average")
            p[f"pct_{u}_{s}"] = pct
            p[f"dec_{u}_{s}"] = np.ceil(pct * 10).fillna(0).astype(int)
    return p


def build_series(p: pd.DataFrame) -> pd.DataFrame:
    months = np.sort(p["month"].unique())
    code = pd.Categorical(p["month"], categories=months).codes
    nm = len(months)
    ret = p["ret_next"].to_numpy(float)
    cap = p["mcap_w"].to_numpy(float)
    ret_months = (pd.PeriodIndex(months, freq="M") + 1).astype(str)

    def port(mask):
        n = np.bincount(code, weights=mask.astype(float), minlength=nm)
        ew = np.bincount(code, weights=np.where(mask, ret, 0.0), minlength=nm) / np.where(n > 0, n, np.nan)
        cw = np.bincount(code, weights=np.where(mask, cap, 0.0), minlength=nm)
        vw = np.bincount(code, weights=np.where(mask, cap * ret, 0.0), minlength=nm) / np.where(cw > 0, cw, np.nan)
        return {"ew": ew, "vw": vw}, n

    out = []
    for u in UNIVERSES:
        um = p[f"u_{u}"].to_numpy()
        bench, bn = port(um)
        for s in SIGNALS:
            dec = p[f"dec_{u}_{s}"].to_numpy()
            pct = p[f"pct_{u}_{s}"].to_numpy()
            legs = {}
            masks = {f"D{i}": um & (dec == i) for i in range(1, 11)}
            masks["top20"] = um & (np.nan_to_num(pct, nan=0) > 0.8)
            for b, mk in masks.items():
                r, n = port(mk)
                legs[b] = (r, n)
                for w in ("ew", "vw"):
                    out.append(pd.DataFrame({"universe": u, "signal": s, "weight": w, "bucket": b,
                                             "ret_month": ret_months, "ret": r[w], "bench": bench[w], "n": n}))
            for w in ("ew", "vw"):
                out.append(pd.DataFrame({"universe": u, "signal": s, "weight": w, "bucket": "D10-D1",
                                         "ret_month": ret_months, "ret": legs["D10"][0][w] - legs["D1"][0][w],
                                         "bench": 0.0, "n": legs["D10"][1] + legs["D1"][1]}))
        for w in ("ew", "vw"):
            out.append(pd.DataFrame({"universe": u, "signal": "BENCH", "weight": w, "bucket": "universe",
                                     "ret_month": ret_months, "ret": bench[w], "bench": bench[w], "n": bn}))
    return pd.concat(out, ignore_index=True)


def stats(ser: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    s = ser[ser.signal != "BENCH"].copy()
    s["x"] = s["ret"] - s["bench"]
    s["year"] = s["ret_month"].str[:4]
    yearly = (s.groupby(["universe", "signal", "weight", "bucket", "year"])
              .apply(lambda g: (np.prod(1 + g["ret"]) / np.prod(1 + g["bench"]) - 1) * 100
                     if g.name[3] != "D10-D1" else (np.prod(1 + g["ret"]) - 1) * 100, include_groups=False)
              .rename("excess_pct").reset_index())
    rows = []
    for (u, sig, w, b), g in s.groupby(["universe", "signal", "weight", "bucket"], sort=False):
        for per, (a, z) in PERIODS.items():
            gg = g[(g.ret_month >= a) & (g.ret_month <= z)]
            x = gg["x"].dropna()
            yrs = len(gg) / 12
            yy = yearly[(yearly.universe == u) & (yearly.signal == sig) & (yearly.weight == w) & (yearly.bucket == b)
                        & (yearly.year >= a[:4]) & (yearly.year <= z[:4])]["excess_pct"]
            rows.append({
                "universe": u, "signal": sig, "weight": w, "bucket": b, "period": per,
                "excess_pa": 12 * x.mean() * 100,
                "t_stat": x.mean() / (x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 2 else np.nan,
                "tracking_error_pa": x.std(ddof=1) * np.sqrt(12) * 100,
                "info_ratio": x.mean() / x.std(ddof=1) * np.sqrt(12) if len(x) > 2 else np.nan,
                "cagr": (np.prod(1 + gg["ret"]) ** (1 / yrs) - 1) * 100,
                "bench_cagr": (np.prod(1 + gg["bench"]) ** (1 / yrs) - 1) * 100 if b != "D10-D1" else np.nan,
                "cum_rel_end": np.prod(1 + gg["ret"]) / np.prod(1 + gg["bench"]) if b != "D10-D1" else np.nan,
                "months_ahead_pct": (x > 0).mean() * 100,
                "years_ahead": int((yy > 0).sum()), "years": int(len(yy)), "worst_year": yy.min(),
                "avg_n": gg["n"].mean()})
    st = pd.DataFrame(rows)
    return st, yearly


def ic_and_corr(p: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ics, corr, cov = [], [], []
    for u in UNIVERSES:
        um = p[p[f"u_{u}"]]
        rr = um.groupby("month")["ret_next"].rank(pct=True)
        for s in SIGNALS:
            c = f"pct_{u}_{s}"
            d = pd.DataFrame({"month": um["month"], "a": um[c], "r": rr}).dropna()
            ic = d.groupby("month").apply(lambda g: g["a"].corr(g["r"]), include_groups=False)
            ics.append(pd.DataFrame({"universe": u, "signal": s, "month": ic.index.astype(str), "ic": ic.values}))
            yc = um.assign(y=um["month"].dt.year, has=um[c].notna()).groupby("y")["has"].mean()
            cov.append(pd.DataFrame({"universe": u, "signal": s, "year": yc.index, "share_ranked": yc.values}))
        sigs = list(SIGNALS)
        for i, a in enumerate(sigs):
            for b in sigs[i + 1:]:
                d = um[["month", f"pct_{u}_{a}", f"pct_{u}_{b}"]].dropna()
                c = d.groupby("month").apply(lambda g: g.iloc[:, 0].corr(g.iloc[:, 1]), include_groups=False)
                corr.append({"universe": u, "a": a, "b": b, "mean_rank_corr": c.mean(), "min": c.min(),
                             "last": c.iloc[-1]})
    return pd.concat(ics, ignore_index=True), pd.DataFrame(corr), pd.concat(cov, ignore_index=True)


def cumrel(g: pd.DataFrame, ls: bool = False) -> pd.Series:
    if ls:
        v = np.cumprod(1 + g["ret"].to_numpy())
    else:
        v = np.cumprod(1 + g["ret"].to_numpy()) / np.cumprod(1 + g["bench"].to_numpy())
    return pd.Series(v, index=pd.PeriodIndex(g["ret_month"], freq="M").to_timestamp(how="end"))


def charts(run: Path, ser: pd.DataFrame, st: pd.DataFrame, yearly: pd.DataFrame) -> None:
    plt.style.use("default")
    cmap = plt.get_cmap("RdYlGn")
    colors = {"ebv_w10_real_to_mkt": "#7b2d8e", "ebv_w10_to_mkt": "#1f4e9c", "ebv_to_mkt": "#2e8b57", "fresh_ebv_to_mkt": "#e8a33d",
              "book_to_mkt": "#7f7f7f"}
    with PdfPages(run / "charts.pdf") as pdf:
        for u in UNIVERSES:
            # decile bars, full period, each weighting
            fig, axes = plt.subplots(1, 2, figsize=(12, 5.5), sharey=True)
            for ax, w in zip(axes, ("ew", "vw")):
                x = np.arange(10)
                for k, s in enumerate(SIGNALS):
                    t = st[(st.universe == u) & (st.signal == s) & (st.weight == w) & (st.period == "Full 2000-2026")
                           & st.bucket.isin([f"D{i}" for i in range(1, 11)])].set_index("bucket").loc[
                        [f"D{i}" for i in range(1, 11)]]
                    ax.bar(x + (k - 2) * 0.16, t["excess_pa"], 0.16, color=colors[s], label=SHORT[s])
                ax.axhline(0, color="black", lw=0.7)
                ax.set_xticks(x, [f"D{i}" for i in range(1, 11)])
                ax.set_title(f"{W_LABEL[w]}", fontsize=10)
                ax.grid(axis="y", alpha=0.3)
            axes[0].set_ylabel("return over the universe, % a year")
            axes[0].legend(fontsize=8)
            fig.suptitle(f"{UNIVERSES[u]}: decile excess return, 2000-2026 (D10 = cheapest)")
            fig.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)
            # cumulative D10 relative and D10-D1, per weighting
            for w in ("ew", "vw"):
                fig, axes = plt.subplots(2, 1, figsize=(11, 8.5), sharex=True)
                for s in SIGNALS:
                    g = ser[(ser.universe == u) & (ser.signal == s) & (ser.weight == w)]
                    cr = cumrel(g[g.bucket == "D10"])
                    axes[0].plot(cr.index, cr.values, color=colors[s], lw=1.8,
                                 label=f"{SHORT[s]}, cheapest decile ({cr.iloc[-1]:.2f}x)")
                    cr = cumrel(g[g.bucket == "D10-D1"], ls=True)
                    axes[1].plot(cr.index, cr.values, color=colors[s], lw=1.8,
                                 label=f"{SHORT[s]} ({cr.iloc[-1]:.2f}x)")
                for ax in axes:
                    ax.axhline(1, color="grey", lw=0.8)
                    ax.set_yscale("log")
                    ax.grid(alpha=0.3, which="both")
                    ax.legend(loc="upper left", fontsize=8)
                axes[0].set_title(f"{UNIVERSES[u]}, {W_LABEL[w]}: cheapest decile relative to the universe (log)",
                                  fontsize=10)
                axes[1].set_title("Cheapest minus dearest decile, cumulative (log)", fontsize=10)
                fig.tight_layout()
                pdf.savefig(fig)
                plt.close(fig)
            # decile fan for the headline signal
            for s in ("ebv_w10_real_to_mkt", "ebv_to_mkt"):
                fig, ax = plt.subplots(figsize=(11, 6.5))
                g = ser[(ser.universe == u) & (ser.signal == s) & (ser.weight == "ew")]
                for i in range(1, 11):
                    cr = cumrel(g[g.bucket == f"D{i}"])
                    ax.plot(cr.index, cr.values, color=cmap((i - 1) / 9), lw=2.0 if i in (1, 10) else 1.1,
                            label=f"D{i} ({cr.iloc[-1]:.2f}x)")
                ax.axhline(1, color="grey", lw=0.8)
                ax.set_yscale("log")
                ax.set_title(f"{SHORT[s]}: each decile relative to the universe\n{UNIVERSES[u]}, equal-weighted (log)")
                ax.legend(loc="upper left", ncol=2, fontsize=8)
                ax.grid(alpha=0.3, which="both")
                pdf.savefig(fig)
                plt.close(fig)
        # calendar-year excess of the cheapest decile, ex financials
        fig, axes = plt.subplots(2, 1, figsize=(12, 8.5), sharex=True)
        for ax, w in zip(axes, ("ew", "vw")):
            yrs = sorted(yearly.year.unique())
            x = np.arange(len(yrs))
            for k, s in enumerate(SIGNALS):
                y = yearly[(yearly.universe == "exfin") & (yearly.signal == s) & (yearly.weight == w)
                           & (yearly.bucket == "D10")].set_index("year").reindex(yrs)["excess_pct"]
                ax.bar(x + (k - 2) * 0.16, y.values, 0.16, color=colors[s], label=SHORT[s])
            ax.axhline(0, color="black", lw=0.7)
            ax.set_xticks(x, yrs, rotation=70, fontsize=7)
            ax.set_title(f"Cheapest decile, Russell 3000 ex financials, {W_LABEL[w]}: calendar-year return over the universe, %",
                         fontsize=10)
            ax.grid(axis="y", alpha=0.3)
        axes[0].legend(fontsize=8)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)
    log.info("wrote charts.pdf")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    run = Path(ap.parse_args().run)
    run.mkdir(parents=True, exist_ok=True)
    (run / "heartbeat.txt").write_text("loading panel\n")
    p = rank_signals(load_panel(run))
    atomic_parquet(p.assign(month=p.month.astype(str)), run, "panel")
    (run / "heartbeat.txt").write_text("panel done; building series\n")
    ser = build_series(p)
    atomic_parquet(ser, run, "series")
    st, yearly = stats(ser)
    atomic_parquet(st, run, "stats")
    atomic_parquet(yearly, run, "yearly")
    ic, corr, cov = ic_and_corr(p)
    atomic_parquet(ic, run, "ic")
    atomic_parquet(corr, run, "signal_corr")
    atomic_parquet(cov, run, "coverage")
    ics = ic.groupby(["universe", "signal"])["ic"].agg(
        mean_ic="mean", t=lambda v: v.mean() / (v.std() / np.sqrt(v.notna().sum())), months="count").reset_index()
    (run / "heartbeat.txt").write_text("stats done; writing xlsx and charts\n")
    tmp = run / "results.tmp.xlsx"
    with pd.ExcelWriter(tmp) as xw:
        for u in UNIVERSES:
            for w in ("ew", "vw"):
                t = st[(st.universe == u) & (st.weight == w)]
                t.pivot_table(index=["signal", "bucket"], columns="period", values="excess_pa", sort=False)[
                    list(PERIODS)].round(2).to_excel(xw, sheet_name=f"excess_{u}_{w}")
        st.round(3).to_excel(xw, sheet_name="stats_all", index=False)
        ics.round(4).to_excel(xw, sheet_name="rank_ic", index=False)
        corr.round(3).to_excel(xw, sheet_name="signal_rank_corr", index=False)
        cov.pivot_table(index="year", columns=["universe", "signal"], values="share_ranked").round(3).to_excel(
            xw, sheet_name="coverage")
        yearly.pivot_table(index="year", columns=["universe", "signal", "weight", "bucket"],
                           values="excess_pct").round(2).to_excel(xw, sheet_name="yearly_excess")
        b = ser[ser.signal == "BENCH"]
        b.to_excel(xw, sheet_name="benchmark_monthly", index=False)
    os.replace(tmp, run / "results.xlsx")
    charts(run, ser, st, yearly)
    hl = st[st.bucket.isin(["D1", "D10", "top20", "D10-D1"])]
    summary = {"signals": SIGNALS, "universes": UNIVERSES, "formation": [FORM_START, FORM_END],
               "periods": PERIODS, "rank_ic": ics.round(4).to_dict(orient="records"),
               "signal_rank_corr": corr.round(3).to_dict(orient="records"),
               "cells": hl.round(3).to_dict(orient="records")}
    (run / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    for u in UNIVERSES:
        for w in ("ew", "vw"):
            t = st[(st.universe == u) & (st.weight == w)]
            log.info("\n%s %s excess %% a year:\n%s", u, w,
                     t.pivot_table(index=["signal", "bucket"], columns="period", values="excess_pa", sort=False)[
                         list(PERIODS)].round(2).to_string())
    log.info("\nrank IC:\n%s\nsignal rank corr:\n%s", ics.round(4).to_string(), corr.round(3).to_string())
    (run / "heartbeat.txt").write_text("done\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
