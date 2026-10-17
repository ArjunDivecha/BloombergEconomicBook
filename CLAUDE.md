# CLAUDE.md — BloomEconomicBook (operator's manual for coding agents)

## Purpose
Builds an "Economic Book Value" (EBV) equity base — GAAP common equity + cumulative net
buybacks + capitalized R&D — turns it into a `P / Economic Book` multiple, and backtests
cap-weighted cheap-half Russell 1000 portfolios (by P/B vs by P/EconBook) against `SPX Index`.
Research prototype, **not** a production PIT backtester (see Gotchas: reporting-lag look-ahead).
All fundamentals/prices come live from Bloomberg via BLPAPI — nothing runs without a terminal.

## Architecture map (absolute paths)
- `/Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/ebv_pipeline.py` — core library: Bloomberg field discovery (`resolve_field_map`), `bdh`/`bdp` request helpers, `compute_ebv`, `rd_capital_stock`. Also runnable standalone for single-name EBV vs Bloomberg P/B.
- `.../backtest_value_signals.py` — the main event. Imports `FieldChoice`, `compute_ebv`, `resolve_field_map` from `ebv_pipeline`. Builds per-security monthly panels (`load_or_build_security_panel`), runs the cheap-half cap-weight backtest (`backtest_cap_weight`), writes performance summary.
- `.../fetch_riy_pit_membership.py` — builds the point-in-time Russell 1000 membership CSV from `RIY Index` via `INDX_MWEIGHT_HIST` + `END_DATE_OVERRIDE`. Run this first; the backtest consumes its output.
- `.../plot_relative_returns.py` — pandas/matplotlib only (no Bloomberg); plots cumulative relative return vs SPX from a `backtest_timeseries.csv`.

## Commands that work
All Bloomberg scripts MUST run under the OpusBloomberg conda env (has `blpapi`); the repo's own
Python does not. Terminal must be open and logged in on the Parallels Windows VM first.
```bash
cd "/Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook"
ENV="/Users/arjundivecha/Dropbox/AAA Backup/A Working/OpusBloomberg/.venv"
# 1) PIT membership (run first)  (unverified — needs Bloomberg)
conda run -p "$ENV" python fetch_riy_pit_membership.py --start-year 2000 --end-year 2025 --out outputs/r1000_pit_membership_2000_2025.csv
# 2) Full backtest              (unverified — needs Bloomberg; long/expensive, do NOT run casually)
conda run -p "$ENV" python backtest_value_signals.py --start-year 2000 --end-year 2025 \
  --pit-membership-csv outputs/r1000_pit_membership_2000_2025.csv --max-assets 1200 \
  --out-dir outputs_backtest_pit_2000_2025_full
# 3) Plot (verified: pandas+matplotlib only, no Bloomberg)
python3 plot_relative_returns.py --input outputs_backtest_pit_2000_2025_full/backtest_timeseries.csv \
  --output outputs_backtest_pit_2000_2025_full/relative_return_vs_spx.png
```
- Syntax check (verified 2026-07-07): `python3 -m py_compile ebv_pipeline.py backtest_value_signals.py fetch_riy_pit_membership.py plot_relative_returns.py`.
- `--host`/`--port` default to `10.211.55.3:8194`. Per global CLAUDE.md, `BBG()` from OpusBloomberg auto-detects the VM IP; the hardcoded default here can be stale if Parallels switches subnets — override with `--host`.

## Data locations
- Input universe: `outputs/r1000_pit_membership_2000_2025.csv` (date, member_code, security).
- Best current run: `outputs_backtest_pit_2000_2025_full/` — `performance_summary.csv`, `backtest_timeseries.csv`, `security_panel.csv`, `run_metadata.json`, `relative_return_vs_spx.png`.
- Other `outputs_backtest_*` dirs are smaller test/smoke runs (150, 250, smoke, full_test). Per-security panels are cached in each run's `cache/` (git-ignored).
- Total ~120 MB of outputs; only cache dirs + `outputs_multi/` are git-ignored — the CSV/PNG artifacts are NOT ignored and would be committed if you `git add -A`.

## Conventions & gotchas (repo-specific)
- **Reporting-lag look-ahead (headline correctness bug).** `load_or_build_security_panel` joins annual fundamentals at fiscal-period-end and `.ffill()`s onto months with **zero reporting lag** (`backtest_value_signals.py:285-289`). Fiscal-year-end fundamentals become "known" the same month, ~60-120 days early. This inflates the reported EconBook alpha. See FABLE.md P0 + embedded contract.
- **Universe truncation is silent and alphabetical.** `universe = universe[:args.max_assets]` after `sorted(...)` (`backtest_value_signals.py:457`); default `--max-assets` is **80**. The full run used 1200. If unique names over the window exceed the cap, everything alphabetically past it is dropped with no warning. For a true all-names run, raise the cap well above the unique-name count.
- **`RET_1M` = `PX_LAST.pct_change()`** (`:298`) ignores month gaps: a security missing a month gets a 2-month return mislabeled as 1-month. No calendar reindex.
- **Price returns only, no dividends** — both strategies and SPX use `PX_LAST`, so the comparison is internally consistent but understates total return.
- **`INDX_MEMBERS` does not vary by date override in this environment** — that's why membership uses `INDX_MWEIGHT_HIST` (weights come back as `-0.000000`, so it is a membership feed only, not weights). Don't "fix" it back to `INDX_MEMBERS`.
- **`//blp/apiflds` quirks**: `FieldSearchRequest` rejects `maxResults`; mnemonics live under `fieldInfo.mnemonic`. Don't reintroduce either.
- **BLPAPI plumbing is duplicated** between `ebv_pipeline.py` and `backtest_value_signals.py` (`start_session`, `open_service`, event collection, `bdh`). Fix in both or refactor (FABLE.md P2 / ARJUN.md: migrate to OpusBloomberg `BBG`).

## Current state
Active research prototype; last commit 2026-06-25, only 2 commits total. Working tree has
uncommitted edits to all four scripts — **verified these are documentation-header additions only,
no logic change** (`git diff`). No CLAUDE.md existed before this file, so no backup was needed.
Headline result (full 2000-2025 run, before the lag fix): EconBook cheap-half 12.8% ann /
Sharpe 0.52 vs SPX 7.6% / 0.50 vs P/B 6.9% — treat as look-ahead-inflated until FABLE.md P0 lands.


## Cross-session messaging

Claude Code sessions can message each other directly. `ListAgents` (or `/list-agents`, `/peers`)
lists reachable sessions; `SendMessage` delivers plain text to one by name. Same-machine delivery
uses a local socket; cross-machine is reply-only via Remote Control. Use it to hand off a finding
to a session working elsewhere instead of relaying it through the user. A message is text only —
never conversation history or files; to share full context, resume the session instead.
