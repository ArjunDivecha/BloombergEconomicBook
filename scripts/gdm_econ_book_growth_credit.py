"""
=============================================================================
SCRIPT NAME: gdm_econ_book_growth_credit.py
=============================================================================

PURPOSE:
    Tests Arjun's growth credit for the Shiller economic book (2026-10-17): "build in a credit for
    growth over those 10 years. Let's use the r2 of the fit over those 10 observations times the
    slope ... a company that constantly grew will get more credit than one that had volatile
    earnings."

    For every annual filing t (GDM economic book v2.2, point in time), the ten annual filings
    t-9..t give ten economic book values in real dollars:
        B_j = (ebv_j - cumulative payouts through t-9) / CPI_j        j = t-9..t
    i.e. the reported book at the start of the window plus that window's buybacks (net of
    issuance), dividends and capitalised R&D, deflated by US CPI-U. Because economic book adds every
    payout back, B changes each year by the company's earnings, so its growth rate is close to the
    real return on economic book. A straight line through log B_j against fiscal year end gives
    slope g (log growth a year) and R2; credit = clip(R2 x g, -0.30, +0.30).
    Eligible: ten consecutive annual filings spanning 8.5-9.6 years, no gap over 1.5 years, B_j > 0
    in every year. Ineligible stocks get credit 0, so they keep their plain Shiller value and the
    ranked universe is identical to the Shiller factor's.

    Signals (declared before any return was looked at; higher = cheaper):
      shiller_h0     ebv_w10_real / market value  (the published Shiller Price to Econ Book, the baseline)
      gc_h2.5        ebv_w10_real x exp(2.5 x credit) / market value
      gc_h5          ebv_w10_real x exp(5 x credit) / market value         HEADLINE
      gc_h10         ebv_w10_real x exp(10 x credit) / market value
      slope_h5       ebv_w10_real x exp(5 x clip(g)) / market value        ablation: no R2 shrinkage
      credit_only    R2 x g alone, eligible stocks only (D10 = most credit): the credit's own return
    The decile engine (universe, delisting returns, D10-D1, Full/sub-period/5y/3y/1y windows,
    rank IC) is reused unchanged from gdm_econ_book_deciles.py v1.1 so results compare directly
    with the 2026-10-16 study. Correlations with the alpha library's Quality and Growth factors
    show whether the credit is new information or Quality relabelled. Gross, no costs.

INPUT FILES (resolved through gdm.dataset / gdm.alphas, absolute paths at 2026-10-17):
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/econ_book/econ_book_filings.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/equities/data/econ_book/econ_book_monthly.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/alphas/data/monthly/quality.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/alphas/data/monthly/growth.parquet
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Global Data Mart/sources/alphas/data/monthly/growth_cbop.parquet
    plus the universe/return inputs of gdm_econ_book_deciles.py (membership, research vintage
    DuckDB, CUR_MKT_CAP, security_reference, delisting_outcomes, security_cik_map) via
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/Growth Strategy Research/src/growth/panel.py

OUTPUT FILES (RUN = /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/runs/<timestamp>_gdm_econ_book_growth_credit):
    RUN/credit_filings.parquet  per annual filing: slope, r2, credit, eligible
    RUN/credit_diag.parquet     R2 / slope / credit quantiles by fiscal year
    RUN/panel.parquet           per stock-month: universe flags, ret_next, each signal and its pct/decile
    RUN/series.parquet, stats.parquet, yearly.parquet, ic.parquet, coverage.parquet, signal_corr.parquet
    RUN/alpha_corr.parquet      mean monthly rank correlation of the signals with Quality and Growth factors
    RUN/results.xlsx            the tables above
    RUN/charts.pdf              R2 histogram, decile bars, cumulative D10 and D10-D1, yearly differences
    RUN/summary.json            headline numbers
    RUN/run.log, RUN/heartbeat.txt

VERSION: 1.0   LAST UPDATED: 2026-10-17   AUTHOR: Claude (for Arjun Divecha)
DEPENDENCIES: pandas, numpy, pyarrow, duckdb, matplotlib, openpyxl (the Growth project's .venv);
    gdm; gdm_econ_book_deciles.py in this folder.
USAGE:
    "/Users/arjundivecha/Dropbox/AAA Backup/A Working/Growth Strategy Research/.venv/bin/python" \
        gdm_econ_book_growth_credit.py --run "<RUN>" 2>&1 | tee "<RUN>/run.log"
=============================================================================
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gdm_econ_book_deciles as D  # noqa: E402
from gdm import alphas, dataset  # noqa: E402  (path set by D)

log = D.log
WINDOW, CLIP = 10, 0.30
SIGNALS = {
    "shiller_h0": "Shiller Price to Econ Book (baseline, no credit)",
    "gc_h2.5": "Shiller econ book x exp(2.5 x R2 x slope) / market value",
    "gc_h5": "Shiller econ book x exp(5 x R2 x slope) / market value (headline)",
    "gc_h10": "Shiller econ book x exp(10 x R2 x slope) / market value",
    "slope_h5": "Shiller econ book x exp(5 x slope) / market value (no R2 shrinkage)",
    "credit_only": "Growth credit R2 x slope alone (higher = more credit)",
}
SHORT = {"shiller_h0": "Shiller (no credit)", "gc_h2.5": "credit, 2.5 yrs", "gc_h5": "credit, 5 yrs",
         "gc_h10": "credit, 10 yrs", "slope_h5": "slope only, 5 yrs", "credit_only": "credit alone"}
COLORS = {"shiller_h0": "#7b2d8e", "gc_h2.5": "#9ecae1", "gc_h5": "#1f4e9c", "gc_h10": "#08306b",
          "slope_h5": "#e8a33d", "credit_only": "#2e8b57"}
ANY_SIGN = {"credit_only"}           # ranked on any finite value; the rest need a positive value
ALPHA_REFS = ["quality", "growth", "growth_cbop"]


def growth_credit() -> pd.DataFrame:
    cols = ["security", "period_end_date", "period_type", "ebv", "cum_net_buyback", "cum_dividends", "cpi_ref"]
    f = pd.read_parquet(dataset("equities.econ_book_filings", start="2000-01-01", end="2026-06-30"), columns=cols)
    a = f[f.period_type == "annual"].sort_values(["security", "period_end_date"]).reset_index(drop=True)
    g = a.groupby("security", sort=False)
    yrs = pd.Series((pd.to_datetime(a.period_end_date) - pd.Timestamp("1970-01-01")).dt.days.to_numpy() / 365.25)
    base = (g["cum_net_buyback"].shift(WINDOW - 1) + g["cum_dividends"].shift(WINDOW - 1)).to_numpy()
    X = np.full((len(a), WINDOW), np.nan)
    Y = np.full((len(a), WINDOW), np.nan)
    for k in range(WINDOW):
        X[:, k] = yrs.groupby(a.security).shift(k).to_numpy()
        B = (g["ebv"].shift(k).to_numpy() - base) / g["cpi_ref"].shift(k).to_numpy()
        Y[:, k] = np.where(B > 0, np.log(np.where(B > 0, B, 1.0)), np.nan)
    full = np.isfinite(X).all(1)
    span = X[:, 0] - X[:, WINDOW - 1]
    with np.errstate(invalid="ignore"):
        maxgap = np.where(full, (-np.diff(np.where(full[:, None], X, 0.0), axis=1)).max(1), np.nan)
    ok = full & np.isfinite(Y).all(1) & (span > 8.5) & (span < 9.6) & (maxgap < 1.5)
    xm, ym = X.mean(1, keepdims=True), Y.mean(1, keepdims=True)
    sxy, sxx, syy = ((X - xm) * (Y - ym)).sum(1), ((X - xm) ** 2).sum(1), ((Y - ym) ** 2).sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        slope = sxy / sxx
        r2 = np.where(syy > 0, sxy ** 2 / (sxx * syy), 0.0)
    a["eligible"] = ok
    a["why_not"] = np.select([~full, full & ~np.isfinite(Y).all(1), ~ok], ["fewer than 10 annual filings",
                             "zero or negative book in the window", "irregular fiscal years"], "")
    a["slope"] = np.where(ok, slope, np.nan)
    a["r2"] = np.where(ok, r2, np.nan)
    a["credit"] = np.clip(a.r2 * a.slope, -CLIP, CLIP)
    a["slope_clipped"] = np.clip(a.slope, -CLIP, CLIP)
    log.info("growth credit: %d annual filings, %d eligible; reasons %s", len(a), ok.sum(),
             a.why_not.value_counts().to_dict())
    return a[["security", "period_end_date", "eligible", "why_not", "slope", "r2", "credit", "slope_clipped"]]


def load_panel(cr: pd.DataFrame) -> pd.DataFrame:
    p = D.build_panel(D.FORM_START, D.FORM_END, open_holdout=True)
    p = p[p["in_base"] & p["ret_next"].notna()].copy()
    eb = pd.read_parquet(dataset("equities.econ_book_monthly", start="2000-01-01", end="2026-06-30"),
                         columns=["security", "month_end", "period_end_date", "ebv_w10_real", "ebv_w10_real_to_mkt", "mcap_usd"])
    eb["month"] = pd.to_datetime(eb["month_end"]).dt.to_period("M")
    eb = eb[eb.month >= pd.Period(D.FORM_START, "M")].merge(cr, on=["security", "period_end_date"], how="left")
    c = eb.credit.fillna(0.0)                      # ineligible: no credit, plain Shiller value
    base = eb.ebv_w10_real / eb.mcap_usd
    assert np.allclose(base.dropna(), eb.ebv_w10_real_to_mkt[base.notna()], rtol=1e-9), "Shiller ratio mismatch"
    eb["shiller_h0"] = base
    for h in (2.5, 5, 10):
        eb[f"gc_h{h:g}"] = base * np.exp(h * c)
    eb["slope_h5"] = base * np.exp(5 * eb.slope_clipped.fillna(0.0))
    eb["credit_only"] = eb.credit.where(base > 0)
    p = p.merge(eb[["security", "month", "eligible", "slope", "r2", "credit"] + list(SIGNALS)], on=["security", "month"], how="left")
    p["u_all"] = True
    p["u_exfin"] = ~p["sector"].isin(D.EXCLUDED_SECTORS)
    p["mcap_w"] = p["mcap"].where(p["mcap"] > 0, 0.0).fillna(0.0)
    keep = ["security", "month", "sector", "mcap", "mcap_w", "ret_next", "ret_src", "u_all", "u_exfin",
            "eligible", "slope", "r2", "credit"] + list(SIGNALS)
    p = p[keep].reset_index(drop=True)
    log.info("panel: %d stock-months, %d securities, %s..%s", len(p), p.security.nunique(), p.month.min(), p.month.max())
    return p


def rank_signals(p: pd.DataFrame) -> pd.DataFrame:
    for u in D.UNIVERSES:
        um = p[f"u_{u}"]
        for s in SIGNALS:
            ok = um & p[s].notna() & np.isfinite(p[s]) & ((p[s] > 0) | (s in ANY_SIGN))
            pct = pd.Series(np.nan, index=p.index)
            pct[ok] = p.loc[ok].groupby("month")[s].rank(pct=True, method="average")
            p[f"pct_{u}_{s}"] = pct
            p[f"dec_{u}_{s}"] = np.ceil(pct * 10).fillna(0).astype(int)
    return p


def alpha_corr(p: pd.DataFrame) -> pd.DataFrame:
    ref = alphas.load(ALPHA_REFS, start="2000-01-01", end="2026-06-30", wide=True)
    ref["month"] = pd.to_datetime(ref["date"]).dt.to_period("M")
    rows = []
    for u in D.UNIVERSES:
        um = p[p[f"u_{u}"]].merge(ref.drop(columns="date"), on=["security", "month"], how="left")
        for s in SIGNALS:
            for r in ALPHA_REFS:
                d = um[["month", f"pct_{u}_{s}", r]].dropna()
                c = d.groupby("month").apply(lambda g: g.iloc[:, 0].rank().corr(g.iloc[:, 1].rank()), include_groups=False)
                rows.append({"universe": u, "signal": s, "alpha_factor": r, "mean_rank_corr": c.mean(),
                             "months": int(c.notna().sum()), "avg_names": d.groupby("month").size().mean()})
    return pd.DataFrame(rows)


def diag(cr: pd.DataFrame) -> pd.DataFrame:
    e = cr[cr.eligible].assign(fy=pd.to_datetime(cr.period_end_date).dt.year)
    q = [0.1, 0.25, 0.5, 0.75, 0.9]
    out = []
    for fy, g in e.groupby("fy"):
        row = {"fiscal_year": fy, "n": len(g), "share_r2_below_0.5": (g.r2 < 0.5).mean()}
        for c in ("r2", "slope", "credit"):
            row.update({f"{c}_p{int(x * 100)}": g[c].quantile(x) for x in q})
        out.append(row)
    return pd.DataFrame(out)


def charts(run: Path, cr: pd.DataFrame, ser: pd.DataFrame, st: pd.DataFrame, yearly: pd.DataFrame) -> None:
    plt.style.use("default")
    with PdfPages(run / "charts.pdf") as pdf:
        e = cr[cr.eligible & (pd.to_datetime(cr.period_end_date).dt.year >= 1999)]
        fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
        axes[0].hist(e.r2, bins=50, color="#1f4e9c")
        axes[0].set_title("R2 of the 10-year fit (annual filings 1999+)", fontsize=10)
        axes[1].hist(e.slope.clip(-0.4, 0.5), bins=60, color="#e8a33d")
        axes[1].set_title("Slope: real growth of economic book, log a year", fontsize=10)
        axes[2].scatter(e.slope.clip(-0.4, 0.5), e.r2, s=1, alpha=0.08, color="#2e8b57")
        axes[2].set_xlabel("slope")
        axes[2].set_ylabel("R2")
        axes[2].set_title("R2 against slope", fontsize=10)
        for ax in axes:
            ax.grid(alpha=0.3)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)
        for u in D.UNIVERSES:
            fig, axes = plt.subplots(1, 2, figsize=(13, 5.5), sharey=True)
            for ax, w in zip(axes, ("ew", "vw")):
                x = np.arange(10)
                for k, s in enumerate(SIGNALS):
                    t = st[(st.universe == u) & (st.signal == s) & (st.weight == w) & (st.period == "Full 2000-2026")
                           ].set_index("bucket").loc[[f"D{i}" for i in range(1, 11)]]
                    ax.bar(x + (k - 2.5) * 0.13, t["excess_pa"], 0.13, color=COLORS[s], label=SHORT[s])
                ax.axhline(0, color="black", lw=0.7)
                ax.set_xticks(x, [f"D{i}" for i in range(1, 11)])
                ax.set_title(D.W_LABEL[w], fontsize=10)
                ax.grid(axis="y", alpha=0.3)
            axes[0].set_ylabel("return over the universe, % a year")
            axes[0].legend(fontsize=8)
            fig.suptitle(f"{D.UNIVERSES[u]}: decile excess return, 2000-2026 (D10 = cheapest / most credit)")
            fig.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)
            for w in ("ew", "vw"):
                fig, axes = plt.subplots(2, 1, figsize=(11, 8.5), sharex=True)
                for s in SIGNALS:
                    g = ser[(ser.universe == u) & (ser.signal == s) & (ser.weight == w)]
                    c1 = D.cumrel(g[g.bucket == "D10"])
                    axes[0].plot(c1.index, c1.values, color=COLORS[s], lw=1.6, label=f"{SHORT[s]} ({c1.iloc[-1]:.2f}x)")
                    c2 = D.cumrel(g[g.bucket == "D10-D1"], ls=True)
                    axes[1].plot(c2.index, c2.values, color=COLORS[s], lw=1.6, label=f"{SHORT[s]} ({c2.iloc[-1]:.2f}x)")
                for ax in axes:
                    ax.axhline(1, color="grey", lw=0.8)
                    ax.set_yscale("log")
                    ax.grid(alpha=0.3, which="both")
                    ax.legend(loc="upper left", fontsize=8)
                axes[0].set_title(f"{D.UNIVERSES[u]}, {D.W_LABEL[w]}: cheapest decile relative to the universe (log)", fontsize=10)
                axes[1].set_title("Cheapest minus dearest decile, cumulative (log)", fontsize=10)
                fig.tight_layout()
                pdf.savefig(fig)
                plt.close(fig)
        fig, axes = plt.subplots(2, 1, figsize=(12, 8.5), sharex=True)
        for ax, w in zip(axes, ("ew", "vw")):
            yrs = sorted(yearly.year.unique())
            y0 = yearly[(yearly.universe == "exfin") & (yearly.signal == "shiller_h0") & (yearly.weight == w)
                        & (yearly.bucket == "D10")].set_index("year").reindex(yrs)["excess_pct"]
            y5 = yearly[(yearly.universe == "exfin") & (yearly.signal == "gc_h5") & (yearly.weight == w)
                        & (yearly.bucket == "D10")].set_index("year").reindex(yrs)["excess_pct"]
            ax.bar(np.arange(len(yrs)), (y5 - y0).values, color="#1f4e9c")
            ax.axhline(0, color="black", lw=0.7)
            ax.set_xticks(np.arange(len(yrs)), yrs, rotation=70, fontsize=7)
            ax.set_title(f"Cheapest decile, ex financials, {D.W_LABEL[w]}: credit (5 yrs) minus no credit, "
                         "calendar-year excess, percentage points", fontsize=10)
            ax.grid(axis="y", alpha=0.3)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)
    log.info("wrote charts.pdf")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    run = Path(ap.parse_args().run)
    run.mkdir(parents=True, exist_ok=True)
    D.SIGNALS, D.SHORT = SIGNALS, SHORT          # the reused engine iterates D.SIGNALS
    (run / "heartbeat.txt").write_text("computing growth credit\n")
    cr = growth_credit()
    D.atomic_parquet(cr, run, "credit_filings")
    dg = diag(cr)
    D.atomic_parquet(dg, run, "credit_diag")
    (run / "heartbeat.txt").write_text("loading panel\n")
    p = rank_signals(load_panel(cr))
    D.atomic_parquet(p.assign(month=p.month.astype(str)), run, "panel")
    (run / "heartbeat.txt").write_text("building series\n")
    ser = D.build_series(p)
    D.atomic_parquet(ser, run, "series")
    st, yearly = D.stats(ser)
    D.atomic_parquet(st, run, "stats")
    D.atomic_parquet(yearly, run, "yearly")
    ic, corr, cov = D.ic_and_corr(p)
    D.atomic_parquet(ic, run, "ic")
    D.atomic_parquet(corr, run, "signal_corr")
    D.atomic_parquet(cov, run, "coverage")
    (run / "heartbeat.txt").write_text("alpha correlations\n")
    ac = alpha_corr(p)
    D.atomic_parquet(ac, run, "alpha_corr")
    ics = ic.groupby(["universe", "signal"])["ic"].agg(
        mean_ic="mean", t=lambda v: v.mean() / (v.std() / np.sqrt(v.notna().sum())), months="count").reset_index()
    elig = p[p.u_exfin & p.shiller_h0.gt(0)].groupby(p.month.dt.year)["eligible"].apply(lambda s: s.fillna(False).astype(bool).mean())
    tmp = run / "results.tmp.xlsx"
    with pd.ExcelWriter(tmp) as xw:
        for u in D.UNIVERSES:
            for w in ("ew", "vw"):
                t = st[(st.universe == u) & (st.weight == w)]
                t.pivot_table(index=["signal", "bucket"], columns="period", values="excess_pa", sort=False)[
                    list(D.PERIODS)].round(2).to_excel(xw, sheet_name=f"excess_{u}_{w}")
        st.round(3).to_excel(xw, sheet_name="stats_all", index=False)
        ics.round(4).to_excel(xw, sheet_name="rank_ic", index=False)
        corr.round(3).to_excel(xw, sheet_name="signal_rank_corr", index=False)
        ac.round(3).to_excel(xw, sheet_name="corr_with_alpha_library", index=False)
        dg.round(4).to_excel(xw, sheet_name="credit_by_fiscal_year", index=False)
        elig.rename("share_with_credit").round(3).to_frame().to_excel(xw, sheet_name="credit_coverage_exfin")
        cov.pivot_table(index="year", columns=["universe", "signal"], values="share_ranked").round(3).to_excel(xw, sheet_name="coverage")
        yearly.pivot_table(index="year", columns=["universe", "signal", "weight", "bucket"],
                           values="excess_pct").round(2).to_excel(xw, sheet_name="yearly_excess")
    os.replace(tmp, run / "results.xlsx")
    charts(run, cr, ser, st, yearly)
    hl = st[st.bucket.isin(["D1", "D10", "top20", "D10-D1"])]
    summary = {"signals": SIGNALS, "window": WINDOW, "clip": CLIP, "universes": D.UNIVERSES,
               "formation": [D.FORM_START, D.FORM_END], "periods": D.PERIODS,
               "credit_coverage_exfin_by_year": elig.round(3).to_dict(),
               "rank_ic": ics.round(4).to_dict(orient="records"), "signal_rank_corr": corr.round(3).to_dict(orient="records"),
               "alpha_corr": ac.round(3).to_dict(orient="records"), "cells": hl.round(3).to_dict(orient="records")}
    (run / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    for u in D.UNIVERSES:
        for w in ("ew", "vw"):
            t = st[(st.universe == u) & (st.weight == w) & st.bucket.isin(["D10", "D1", "D10-D1"])]
            log.info("\n%s %s excess %% a year:\n%s", u, w, t.pivot_table(index=["signal", "bucket"], columns="period",
                     values="excess_pa", sort=False)[list(D.PERIODS)].round(2).to_string())
    log.info("\nrank IC:\n%s\nsignal rank corr:\n%s\nalpha corr:\n%s\ncredit coverage:\n%s", ics.round(4).to_string(),
             corr.round(3).to_string(), ac.round(3).to_string(), elig.round(3).to_string())
    (run / "heartbeat.txt").write_text("done\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
