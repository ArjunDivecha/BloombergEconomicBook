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
