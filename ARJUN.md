# ARJUN.md — BloomEconomicBook

## What this repo is worth

**Alive, small, and promising — but the headline number is not yet trustworthy.** This is a clean
one-signal research prototype: you defined an intangibles-adjusted, buyback-neutral book value
("Economic Book"), built the P/EconBook multiple, and backtested cheap-half cap-weighted Russell
1000 vs SPX. The current full-run result (EconBook 12.8% ann / Sharpe 0.52 vs SPX 7.6%) is
attractive *but inflated by look-ahead*: fundamentals are used with zero reporting lag (FABLE.md P0).
Until that's fixed, treat 12.8% as an upper bound, not a finding.

Name note: despite "Book" in the title this is **not** a manuscript/ghostwriting repo — "Bloom" =
Bloomberg, "Economic Book" = economic book value. It has nothing to do with your `Book` repo or the
book-ghostwriter skill. Its real siblings are the **factor-signal** repos: the T2 Factor Timing
family, QScreen (A Complete), and Pattern. It is not superseded by any of them — none of them
implement this specific EconBook construction — but it is currently a standalone dead-end: the
signal isn't exported anywhere the rest of your stack can consume it.

## Extensions ranked by value ÷ effort

1. **Fix the look-ahead, then re-run once and believe the number (P0).** Highest value/effort:
   without it every downstream idea inherits a biased signal. First step: run the FABLE.md contract
   in Build Mode, then one clean 2000-2025 run. Reuses: OpusBloomberg for the re-pull.
2. **Ship EconBook as a monthly cross-sectional signal file, not just a backtest.** Emit a
   `date × security → PX_TO_ECON_BOOK` z-score panel. That's the artifact QScreen and the T2 Factor
   Timing repos can actually ingest — turning this from a one-off study into a factor in your library.
   First step: add a `--emit-signal-panel` flag writing a tidy parquet. Reuses: QScreen, T2 Factor
   Timing Fuzzy Value as the consumer.
3. **Run it through the QuantConnect/LEAN backtest harness for an independent second opinion.** Your
   backtest skill (34-country-ETF universe) is ETF-oriented, but the harness + benchmarking discipline
   (Full/5y/3y/1y vs benchmark) is exactly what would stress-test whether EconBook survives costs and
   turnover that this repo ignores. First step: export selections as a LEAN-consumable weight file.
4. **Add total-return + transaction-cost realism.** Swap `PX_LAST` for total-return fields and add a
   turnover/cost haircut. First step: replace the price field in the monthly pull. Reuses: OpusBloomberg.
5. **Decompose the signal: is the edge R&D-capitalization or buyback-add-back?** Run the backtest with
   each EBV component toggled off. Cheap ablation that tells you *why* it works (or that it's just a
   tech-tilt from R&D). First step: add `--ebv-components` flags. Reuses: personal-knowledge MCP to
   log the finding as a durable view.

## Quick wins (< 1 hour)

- **Raise/guard `--max-assets`.** Default 80 + silent alphabetical truncation (FABLE.md P1) means a
  casual run quietly tests only A–B tickers. Make the cap warn loudly and record the drop. 30 min.
- **Add a one-line `README` banner**: "results pre-date the reporting-lag fix; do not cite 12.8%."
- **`git commit` the header-only working-tree changes** so the tree is clean and the next run is
  reproducible from a known state.

## What NOT to do

**Don't expand the universe to global/all-cap or add more exotic EBV adjustments yet.** It's the
tempting move — more names, more intangibles nuance — but it multiplies data cost and complexity on
top of a signal whose *real* (lag-corrected) edge you haven't measured. Prove the edge is real and
survives costs on Russell 1000 first (extensions 1, 3, 4). Scope creep before the P0 fix just buys
you a bigger, more expensive, still-biased backtest.
