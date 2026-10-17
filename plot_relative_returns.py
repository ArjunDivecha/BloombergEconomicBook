"""
=============================================================================
SCRIPT NAME: plot_relative_returns.py
=============================================================================

DESCRIPTION:
    Reads a backtest timeseries CSV containing monthly returns for a
    P/B-based strategy ("pb_ret"), an EconomicBook-based strategy
    ("eb_ret"), and the SPX index ("spx_ret").  For each strategy it
    computes the cumulative relative return vs SPX (only on months
    where both the strategy and SPX have data) and produces a
    line plot comparing the two.  The plot is saved as a PNG and the
    file path is printed to stdout.

    Both input and output paths default to files under the
    outputs_backtest_pit_full_test/ subdirectory and can be
    overridden via the --input and --output CLI flags.

INPUT FILES:
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs_backtest_pit_full_test/backtest_timeseries.csv
        CSV with columns: date, pb_ret, eb_ret, spx_ret.
        Contains monthly backtest returns for the P/B and
        EconomicBook strategies alongside the SPX benchmark.
        Path is configurable via the --input CLI argument.

OUTPUT FILES:
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs_backtest_pit_full_test/relative_return_vs_spx.png
        PNG plot (180 DPI) showing two overlaid line series of
        cumulative relative return (%) vs SPX, one per strategy.
        Path is configurable via the --output CLI argument.

VERSION: 1.0
LAST UPDATED: 2026-06-05
AUTHOR: Arjun Divecha

DEPENDENCIES:
    - argparse
    - matplotlib
    - pandas
    - pathlib

USAGE:
    python plot_relative_returns.py
    python plot_relative_returns.py --input /path/to/timeseries.csv
    python plot_relative_returns.py --output /path/to/plot.png

NOTES:
    - The script requires a Bloomberg EconomicBook backtest output CSV.
    - Relative returns are computed as (cumulative strategy return /
      cumulative SPX return) - 1, then multiplied by 100 for percent.
    - Only months where both the strategy and SPX returns are
      present are used (dropna on the merged active set).
=============================================================================
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def main() -> None:
    p = argparse.ArgumentParser(description="Plot relative cumulative returns vs SPX")
    p.add_argument("--input", type=str, default="outputs_backtest_pit_full_test/backtest_timeseries.csv")
    p.add_argument("--output", type=str, default="outputs_backtest_pit_full_test/relative_return_vs_spx.png")
    args = p.parse_args()

    inp = Path(args.input)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(inp, parse_dates=["date"]).sort_values("date")

    # Build relative wealth on matched active months for each strategy.
    pb_active = df[["date", "pb_ret", "spx_ret"]].dropna().copy()
    eb_active = df[["date", "eb_ret", "spx_ret"]].dropna().copy()

    pb_active["rel"] = ((1.0 + pb_active["pb_ret"]).cumprod() / (1.0 + pb_active["spx_ret"]).cumprod()) - 1.0
    eb_active["rel"] = ((1.0 + eb_active["eb_ret"]).cumprod() / (1.0 + eb_active["spx_ret"]).cumprod()) - 1.0

    plt.figure(figsize=(11, 6.2))
    plt.plot(pb_active["date"], pb_active["rel"] * 100.0, label="Cheap 50% by P/B vs SPX (matched months)", linewidth=2.0)
    plt.plot(eb_active["date"], eb_active["rel"] * 100.0, label="Cheap 50% by P/EconomicBook vs SPX (matched months)", linewidth=2.2)
    plt.axhline(0.0, color="black", linewidth=1.0, alpha=0.6)

    plt.title("Relative Cumulative Return vs SPX (Cap-Weighted, PIT Russell 1000)")
    plt.xlabel("Date")
    plt.ylabel("Relative Return (%)")
    plt.legend(frameon=False)
    plt.grid(alpha=0.25)
    plt.tight_layout()
    plt.savefig(out, dpi=180)
    plt.close()

    print(f"Wrote plot: {out}")


if __name__ == "__main__":
    main()
