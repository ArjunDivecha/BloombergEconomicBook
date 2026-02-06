# BloombergEconomicBook

Bloomberg-based pipeline for constructing Economic Book Value (EBV), comparing valuation signals, and backtesting cap-weighted value strategies vs SPX.

## Main scripts

- `ebv_pipeline.py`: Field discovery + EBV construction + stated P/B vs P/EconBook comparison
- `fetch_riy_pit_membership.py`: Pull PIT Russell 1000 membership (`RIY Index`) by month
- `backtest_value_signals.py`: Cap-weighted monthly backtest (cheap 50% by P/B vs cheap 50% by P/EconBook)
- `plot_relative_returns.py`: Plot relative cumulative return vs SPX

## Notes

- Requires Bloomberg Terminal + BLPAPI connectivity.
- Uses PIT membership CSV for survivorship-bias-aware universe handling.
