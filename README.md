# BloombergEconomicBook

Construct an *economic* version of book value from Bloomberg fundamentals, turn it into a valuation multiple (`P / Economic Book`), and backtest cap-weighted Russell 1000 value portfolios against the S&P 500 (`SPX Index`).

This repo implements **one specific definition** of “economic book value” (EBV): book equity adjusted for (1) buybacks/issuance and (2) capitalized R&D. It is best thought of as an *intangibles-adjusted, buyback-neutral equity base*.

## Growth credit on the Shiller economic book (2026-10-17): no improvement

Arjun's idea: credit steady growers by fitting a line through the last ten years of (real) economic book and adding
R2 x slope as growth. Script `scripts/gdm_econ_book_growth_credit.py`, run
`runs/20261017_010506_gdm_econ_book_growth_credit/`. Credited book = Shiller economic book x exp(H x clip(R2 x slope, +/-30%)),
H = 2.5 / 5 (headline) / 10 years, declared before results; stocks without ten clean annual filings get no credit.

- **Headline (H = 5), Russell 3000 ex financials, 2000-02..2026-06:** the cheapest decile earns +6.0%/yr over the
  universe equal-weighted against +5.8% for plain Shiller (difference +0.2%/yr, t 0.2). Cap-weighted it is worse:
  +2.6% against +4.5% (difference -1.9%/yr, t -0.9).
- **R2 does nothing.** The slope-only version ranks stocks 0.994 alike and performs the same, because R2 is high for
  almost every company with real growth (median 0.93 among names growing over 5% a year); it only bites on flat ones.
- **The credit alone is weakly negative.** Steadiest growers minus least steady: -3.3%/yr equal-weighted, rank IC 0.003.
  Rank correlation with the library's Quality factor 0.31, so it is not Quality relabelled.
- **One real gain:** monthly rank IC rises from 0.014 to 0.019 (difference t 3.2), so the credit improves the ordering
  of the middle of the cross-section, but not the cheapest decile where a portfolio would sit.
- H = 2.5 was the best variant (+0.7%/yr equal-weighted, t 1.7); picked after seeing results, so not adopted.
- The Growth session tested the same fit per share as a standalone growth signal (Growth Strategy Research
  `runs/20261017_005050_econ_book_quality_growth`) and also found no decile pattern.

Verdict: keep Shiller Price to Econ Book as is; no third factor.

## Latest result: point-in-time decile study on the Global Data Mart (2026-10-16)

**This supersedes the old Bloomberg backtest's 12.8% headline. That backtest used fundamentals with no
reporting lag; do not cite it.** The clean re-run uses the Global Data Mart's point-in-time economic book
(v2.2), in which each filing is used only after it was available:
- Script: `scripts/gdm_econ_book_deciles.py`.
- Universe: Russell 3000 point-in-time members, one share class per company, 2000-02 to 2026-06.
- Returns: gross, including delisting losses.
- Benchmark: the whole universe with the same weighting.

The GDM definition of economic book also adds back cumulative dividends, which this repo's original
definition does not.

In Russell 3000 ex financials, equal-weighted, economic book is a clearly better value signal than plain book:

| Signal | Cheapest decile vs universe, % a year | Cheapest minus dearest, % a year (t) |
|---|---|---|
| Shiller (10-year, inflation-adjusted) economic book / market | +5.8 | +11.0 (2.1) |
| Spot economic book / market (all payout years) | +6.3 | +11.6 (2.2) |
| Plain book / market | +3.7 | +7.3 (1.3) |

Cap-weighted it is weak: the spread is about +2.5% a year (t 0.5). Most of the edge came before 2017.
Since then the equal-weighted spread is about +2% to +3% a year. Cap-weighted, it lost about 13% a year,
because the most expensive large caps did best.

Both versions are published to the mart's stock alpha library as `price_to_econ_book` and
`shiller_price_to_econ_book`: a monthly cheapness rank where 1 = cheapest, 2000-01 to 2026-06, read with
`gdm.alphas.load`.

Runs (in `runs/`, git-ignored):
- `20261016_232136_gdm_econ_book_deciles_v22/`: current, including the inflation-adjusted Shiller signal.
- `20261016_204534_gdm_econ_book_deciles/`: first run, nominal signals.
- `20261016_204348_gdm_econ_book_deciles_FAILED_gate/`: the 1996 start was refused by the mart's survivorship
  gate. The vintage is complete only from 2000.

## What “Economic Book” Means In This Repo

### Definition

For fiscal period `t`:

```
EBV_t = CommonEquity_t + CumNetBuybacks_t + RD_CapitalStock_t
```

Where:

- `CommonEquity_t` is total common equity (balance sheet).
- `NetBuybacks_t = Repurchases_t - Issuance_t` (cash-flow line items).
- `CumNetBuybacks_t = sum_{u<=t} NetBuybacks_u` (cumulative through time).
- `RD_CapitalStock_t` is an internally-built “R&D asset” created by capitalizing R&D expense and straight-line amortizing it over `L` years.

Economic book per share:

```
EconomicBookPerShare_t = EBV_t / SharesOutstanding_t
```

Economic book multiple:

```
P / Economic Book = Price / EconomicBookPerShare
```

### Motivation (Intuition)

**1) Buyback-neutral equity**

GAAP book value mechanically falls when a company repurchases shares (cash goes out, equity goes down), even if you think buybacks are just a capital-return decision rather than a “destruction” of the operating capital base. Adding back cumulative net buybacks aims to make the equity base more comparable across firms with different payout policies.

**2) Capitalized R&D**

R&D is expensed under GAAP, but economically it can behave like multi-year investment (creates future benefits). Capitalizing and amortizing R&D builds a rough proxy for an intangible asset that book equity omits.

### “Economic Book” Is Not A Standard Term

Some practitioners use “economic book value” to mean something like the present value of steady-state profits (e.g., NOPAT / WACC) or other constructs. **That is not what this repo does.** Here, EBV is an *adjusted equity base* built from Bloomberg balance sheet, cash flow, and income statement fundamentals.

## Bloomberg Data Model Used

### Field Discovery (No Hardcoded Guesswork)

Bloomberg mnemonics are not always obvious and can vary by entitlement/data model. This repo resolves fields via `//blp/apiflds` (`FieldSearchRequest`) and reads results from:

- `fieldData[i].fieldInfo.mnemonic`
- `fieldData[i].fieldInfo.description`

The scripts still use a **preferred mnemonic list** when available (faster + more deterministic), but discovery is used to confirm/resolve when needed.

#### Note: `//blp/apiflds` Schema Quirks

In this environment:

- `FieldSearchRequest` does **not** accept a `maxResults` element (attempting to set it raises an error).
- Search results expose mnemonics under `fieldInfo.mnemonic` (not `fieldMnemonic` at the top level).

This is why the code parses `fieldInfo.*` and does not try to set `maxResults`.

### Historical Data Retrieval

All market/fundamental history is pulled via `//blp/refdata` `HistoricalDataRequest`:

- **Fundamentals**: `YEARLY` with `periodicityAdjustment=FISCAL`
- **Market data**: `MONTHLY` for `PX_LAST`, `CUR_MKT_CAP`, and `PX_TO_BOOK_RATIO`
- **Benchmark**: `SPX Index` monthly `PX_LAST`

Returns are **price returns** (no dividends) because `PX_LAST` is used for both stocks and SPX.

### Typical Resolved Field Map

For US large caps, the resolver frequently lands on the following (your terminal/entitlements may differ):

- Common equity: `TOT_COMMON_EQY`
- Repurchases: `CF_PURCHSE_OF_COMMN_STOCK` (often negative in cash flow history; code normalizes sign)
- Issuance: `CF_ISSUE_COM_STOCK`
- R&D expense: `IS_RD_EXPEND` (this was the field that actually populated for AAPL annual history; some seemingly related R&D fields did not)
- Shares: `BS_SH_OUT` (preferred); otherwise falls back to an average-share field

## Scripts (What Each One Does)

### 1) `ebv_pipeline.py` (Single-name EBV + valuation comparison)

Purpose:

- Discover the “real” Bloomberg field mnemonics for the EBV ingredients.
- Pull annual fundamentals for one security.
- Build EBV and `P / Economic Book`.
- Compare vs Bloomberg’s stated `PX_TO_BOOK_RATIO`.

Example:

```bash
python ebv_pipeline.py --securities "AAPL US Equity" --start-year 2010 --end-year 2025 --rd-life 5 --out-dir outputs
```

Key outputs:

- `outputs/ebv_panel.csv`: annual EBV components and EBV
- `outputs/ebv_ratio_compare.csv`: single-row comparison vs Bloomberg P/B
- `outputs/field_map.json`: resolved mnemonics actually used

### 2) `fetch_riy_pit_membership.py` (Point-in-time Russell 1000 membership)

Purpose:

- Pull monthly Russell 1000 membership using `RIY Index` (this is the Russell 1000 index identifier used here).
- Uses `INDX_MWEIGHT_HIST` with override `END_DATE_OVERRIDE=YYYYMMDD`.
- Outputs a simple PIT membership file:
  - `date` (month end)
  - `member_code` (Bloomberg member code like `AAPL UW`)
  - `security` (converted to `<code> Equity`)

Why `INDX_MWEIGHT_HIST`?

- In this environment, `INDX_MEMBERS` + date override did not vary (returned essentially the same set across dates).
- `INDX_MWEIGHT_HIST` + `END_DATE_OVERRIDE` *did* vary by date (member counts change), so it is used as the PIT membership source.
- The **weights** inside `INDX_MWEIGHT_HIST` appeared as `-0.000000` here, so we treat it as a membership feed only.

Example:

```bash
python fetch_riy_pit_membership.py --start-year 2000 --end-year 2025 --out outputs/r1000_pit_membership_2000_2025.csv
```

### 3) `backtest_value_signals.py` (Cap-weight value backtest)

Purpose:

- Build a monthly panel per security:
  - monthly: `PX_LAST`, `CUR_MKT_CAP`, `PX_TO_BOOK_RATIO`
  - annual: EBV (from fundamentals), then forward-filled to monthly
  - derived: `PX_TO_ECON_BOOK = PX_LAST / EconBookPerShare`
  - derived: `RET_1M = pct_change(PX_LAST)`
- Backtest two strategies:
  - Cheapest 50% by `PX_TO_BOOK_RATIO`
  - Cheapest 50% by `PX_TO_ECON_BOOK`
- **Cap-weight the selected set** using `CUR_MKT_CAP` (as of signal month). This is *not* using Russell index weights.
- Compare against `SPX Index`.

Selection logic each month `t`:

1. Universe = Russell 1000 PIT members for month `t-1`.
2. Rank by signal at `t-1` (ascending = cheaper).
3. Select `floor(0.5 * eligible_universe)` names.
4. Cap weights at `t-1` using `CUR_MKT_CAP`.
5. Hold for 1 month and realize `RET_1M` at `t`.

Example (extended study):

```bash
python backtest_value_signals.py \
  --start-year 2000 \
  --end-year 2025 \
  --pit-membership-csv outputs/r1000_pit_membership_2000_2025.csv \
  --max-assets 1200 \
  --out-dir outputs_backtest_pit_2000_2025_full
```

Important knobs:

- `--rd-life`: amortization life for the R&D asset (default 5).
- `--max-assets`: caps the number of *unique* securities processed. When using a PIT membership CSV, the current implementation takes the first `N` securities in sorted order. If you want a true “all unique names” run, remove/raise this cap (and consider improving the selection rule).
- `--refresh-cache`: rebuild cached per-security panels.

Key outputs:

- `.../backtest_timeseries.csv`: monthly returns + cumulative returns
- `.../performance_summary.csv`: annualized return/vol, Sharpe, max drawdown
- `.../security_panel.csv`: per-security monthly panel (can be large)
- `.../failures.csv`: symbols that failed or returned empty panels

### 4) `plot_relative_returns.py` (Relative return chart vs SPX)

Plots relative cumulative return vs SPX for both strategies.

Note: the plot uses **matched months** (drops months where a strategy return is `NaN`) so it is consistent with the backtest stats (which are computed on the same non-NaN months).

Example:

```bash
python plot_relative_returns.py \
  --input outputs_backtest_pit_2000_2025_full/backtest_timeseries.csv \
  --output outputs_backtest_pit_2000_2025_full/relative_return_vs_spx.png
```

## Limitations / Sources Of Bias (Read This Before Trusting Results)

This repo is a research prototype, not a production-grade PIT backtester. Major caveats:

- **Fundamentals are not truly point-in-time.**
  - Annual fundamentals are aligned to fiscal period end dates and then forward-filled.
  - We do **not** model reporting lag (filing date) or restatement timing.
  - A production PIT workflow should lag fundamentals (e.g., 60-120 days) or use filing-date-aware data.
- **Universe is PIT, but unique-name sampling can be arbitrary** if you use `--max-assets` with PIT membership.
- **Delistings and missing histories**: many `RIY` member codes are Bloomberg identifiers that may have incomplete market/fundamental history. The backtest drops missing months implicitly via `NaN` handling.
- **Buyback/issuance sign conventions** can vary; this code uses simple absolute-value heuristics to normalize.
- **No transaction costs, turnover constraints, borrow costs, or liquidity screens.**
- **Price returns only** (no dividends). Use total return fields if you want TR backtests.
- **Index-level benchmark is also price-only** (`SPX Index` with `PX_LAST`), so the comparison is consistent but not total-return accurate.

## Repo Layout

- `ebv_pipeline.py` - build EBV and compare valuation multiples for one or more names
- `fetch_riy_pit_membership.py` - build PIT Russell 1000 membership CSV from Bloomberg
- `backtest_value_signals.py` - cap-weight monthly backtest using P/B vs P/EconBook
- `plot_relative_returns.py` - plot relative return vs SPX
- `outputs/` and `outputs_backtest_*/` - sample runs and generated artifacts

## Requirements

- Bloomberg Terminal with BLPAPI enabled and reachable from your Python environment.
- Python packages: `blpapi`, `pandas`, `numpy`, `matplotlib`.

Your host/port can be overridden on the CLI, but defaults assume a BLPAPI endpoint at `10.211.55.3:8194`.
