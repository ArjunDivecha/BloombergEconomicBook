# Economic Book Value (EBV) Deep Dive

## Executive Summary

This document provides a comprehensive deep dive into the Economic Book Value (EBV) concept as implemented in this repository. It explains the theoretical foundations, practical limitations, alternative definitions, and a taxonomy of potential improvements.

**Key Takeaway**: The current EBV implementation is a sensible pragmatic adjustment to GAAP book value, but it can be meaningfully extended along four dimensions: (A) intangible asset modeling, (B) capital return normalization, (C) point-in-time alignment, and (D) backtest hygiene.

---

## 1. What EBV Means In This Repository

### 1.1 Definition

For fiscal period `t`, the current implementation defines:

```
EBV_t = CommonEquity_t + CumNetBuybacks_t + RD_CapitalStock_t
```

Where:

- **CommonEquity_t**: Total common equity from the balance sheet (e.g., `TOT_COMMON_EQY`)
- **NetBuybacks_t** = Repurchases_t - Issuance_t (cash flow line items, sign-normalized)
- **CumNetBuybacks_t** = Σ_{u≤t} NetBuybacks_u (cumulative through time)
- **RD_CapitalStock_t**: Internally-constructed R&D asset created by capitalizing R&D expense and straight-line amortizing over `rd_life` years

Per-share version:

```
EconomicBookPerShare_t = EBV_t / SharesOutstanding_t
```

Valuation multiple:

```
P / Economic Book = Price_t / EconomicBookPerShare_t
```

### 1.2 Motivation

#### Buyback-Neutral Equity

**Problem**: GAAP book value mechanically declines when a company repurchases shares (cash outflow reduces equity) even if the buyback is a neutral capital-return decision rather than destruction of productive capital base. This creates comparability issues between aggressive buyback firms and retain-reinvest firms.

**Solution**: Adding back cumulative net buybacks aims to make the equity base more comparable across firms with different payout policies.

**When This Works Well**:
- Share repurchases are used to return excess capital to shareholders
- Share count declines commensurate with cash outflows
- Buybacks are not overpriced relative to intrinsic value

**When This Can Distort**:
- Companies systematically overpay for buybacks (value-destructive)
- Leverage is used to fund buybacks (capital structure distortion)
- Buybacks signal negative information about future opportunities

#### Capitalized R&D

**Problem**: R&D expenses are immediately deducted under GAAP, but economically R&D creates multi-period benefits (patents, process improvements, product pipelines). Book value understates the economic asset base for R&D-intensive firms.

**Solution**: Capitalize R&D expense and amortize it straight-line over `rd_life` years (default: 5), creating a rough proxy for an intangible R&D asset.

**When This Works Well**:
- R&D spending is investment-like with multi-year payoff
- Firm-specific R&D amortization profile is roughly uniform
- R&D intensity is stable enough to create meaningful capital stock

**When This Can Distort**:
- R&D is expense-like (maintaining existing capabilities rather than creating new assets)
- Amortization life is poorly calibrated (industry heterogeneity)
- Acquired R&D (via M&A) gets counted in goodwill but not explicitly in R&D_stock

### 1.3 "Economic Book Value" Is Not A Standard Term

Some practitioners use "economic book value" to mean entirely different concepts:

- **EVA-style**: Present value of expected economic profits (NOPAT / WACC)
- **Tobin's Q ratio**: Market value / replacement cost of assets
- **Residual income valuation**: Book value + discounted future residual income

**This repository uses a specific, narrow definition**: *GAAP book equity adjusted for buyback neutrality and capitalized R&D as an intangible proxy.*

This is closer to "intangibles-adjusted capital" than to full economic valuation.

---

## 2. Limitations of the Current Implementation

### 2.1 Intangible Asset Model Limitations

1. **R&D Only**: Only R&D is capitalized. Other intangibles (brand, software, customer lists) are ignored.
2. **Straight-Line Amortization**: Assumes linear depreciation, which may not reflect actual R&D benefit decay.
3. **Fixed Amortization Life**: Uses a single `rd_life` parameter (default 5) across all industries. Software firms may have shorter effective lives; pharma may have longer.
4. **No Acquisition Adjustment**: Acquired intangibles (booked to goodwill) are not added/subtracted, potentially double-counting or undercounting intangible assets for M&A-active firms.
5. **No Expense Differentiation**: All R&D expense is capitalized; some R&D may be maintenance expense.

### 2.2 Capital Return Treatment Limitations

1. **Buyback Sign Heuristics**: Uses absolute value normalization (`REP_PURCHASE_POS`, `ISS_SALE_POS`) which may fail for edge cases.
2. **No Treasury Stock Accounting**: Simply adds back cumulative buybacks; doesn't distinguish between retired shares vs. treasury shares.
3. **No Funding Source Analysis**: Doesn't distinguish buybacks funded from excess cash vs. leverage.
4.ASX Dividends Ignored**: Does not adjust for dividend treatment (dividends also reduce equity but are not added back).

### 2.3 Point-in-Time realism Limitations

1. **No Reporting Lag**: Annual fundamentals are aligned to fiscal period end and immediately forward-filled. In reality, 10-K filings lag fiscal year end by 60-120 days.
2. **No Restatement Handling**: Fundamentals reflect current restatements, not what was known at the time.
3. **Partial-Year Alignment**: Fiscal years with partial-year coverage are forward-filled without checks.

### 2.4 Signal Construction Limitations

1. **No Winsorization**: Extreme values of `PX_TO_ECON_BOOK` can distort rankings.
2. **Negative Book Handling**: Firms with negative economic book (distressed or loss-making) are excluded implicitly, but not systematically.
3. **No Liquidity Screens**: Micro-cap or illiquid stocks may dominate cheapest decile signals.

---

## 3. Taxonomy of Improvements

### Category A: Better Intangible Asset Modeling

| Priority | Improvement | Complexity | Bloomberg Field Requirements |
|----------|-------------|------------|------------------------------|
| High | Industry-specific R&D amortization lives | Medium | `GICS_SECTOR_NAME`, `EQY_PRIM_SECURITY_TICKER` |
| High | Add capitalized SG&A (software-specific) | High | `IS_SGA_EXCL_DILUTED_AMT`, `GICS_SECTOR_NAME` |
| Medium | Declining-balance R&D amortization | Low | (New calculation logic) |
| Medium | Add goodwill adjustment option | Medium | `BS_GOODWILL`, `BS_INTANG_ASSETS` |
| Low | Add brand equity cap (marketing expense) | High | `IS_ADVRT_EXPENSE`, industry-specific logic |

**Recommended Starting Point**:
1. Add configurable amortization methods (straight-line vs declining-balance)
2. Add optional goodwill/intangibles subtraction toggle
3. Document industry-specific amortization life as configuration, not code

### Category B: Better Capital Return Normalization

| Priority | Improvement | Complexity | Bloomberg Field Requirements |
|----------|-------------|------------|------------------------------|
| High | Optional treasury stock accounting | High | `BS_TREASURY_STK`, `BS_ISSUED_STOCK` |
| Medium | Add net payout ratio (buybacks + dividends) | Low | `DVD_PAID_LAST`, `DVD_HIST_ALL` |
| Medium | Funded vs unfunded buyback flag | Medium | `CF_NET_BORROWING`, `CF_CASH_EQUIV_CHG` |
| Low | Convertible share treatment | Low | `EQY_FUND_CRNCY`, share classification |

**Recommended Starting Point**:
1. Add net payout option (buybacks + dividends)
2. Add configurable "neutralize issuance" toggle (some issuance is stock-based comp, not growth)

### Category C: Better Point-in-Time Alignment

| Priority | Improvement | Complexity | Bloomberg Field Requirements |
|----------|-------------|------------|------------------------------|
| High | Fundamentals lag parameter (60-120 days) | Low | (Timestamp arithmetic) |
| High | Filing-date-aware data alignment | High | `FILING_DATE`, disclosure table access |
| Medium | Restatement flag | Medium | Bloomberg `RESTatement` metadata |
| Medium | Quarter-level interpolation | Medium | `QUARTERLY` periodicity with fiscal alignment |

**Recommended Starting Point**:
1. Add `--fundamentals-lag-days` CLI flag, default to 90 days
2. Implement lag-aware forward-fill (fundamentals only become available after lag)

### Category D: Backtest Hygiene

| Priority | Improvement | Complexity | Bloomberg Field Requirements |
|----------|-------------|------------|------------------------------|
| High | Signal winsorization (1st/99th pct) | Low | (Cross-sectional percentile calc) |
| High | Liquidity screen (min market cap) | Low | `CUR_MKT_CAP` already available |
| Medium | Turnover and transaction cost estimates | Medium | (From portfolio construction) |
| Medium | Sector-neutral selection | Medium | `GICS_SECTOR_NAME` |
| Medium | Total return benchmark | Low | `TOT_RETURN_INDEX_SPX` or similar |
| Low | Beta adjustment | Low | `BETA_ADJUSTED` field |

**Recommended Starting Point**:
1. Add winsorization flag (default: winsorize at 1st/99th percentile)
2. Add minimum market cap screen (default: $500M)
3. Add turnover estimate output

---

## 4. Recommended Default EBV Specification

Based on analysis, the **recommended default EBV** for most use cases:

```
EBV_Default = CommonEquity + CumNetBuybacks + RD_CapitalStock(rd_life=5, straight_line)
```

**Behavior**:
- Matches current implementation
- Works well for US large-cap equities
- Transparent and simple to implement
- Consistent with academic value factor literature

**Recommendation**: Make this the canonical "EBV-STD" variant in `docs/ebv_variants.md`

---

## 5. Variants to Test

| Variant | Changes | Target Use Case |
|---------|---------|-----------------|
| **EBV-INTANGIBLES** | Add optional goodwill/intangibles | M&A-adjusted firms |
| **EBV-DECLINING** | Declining-balance R&D amortization | Faster R&D decay modeling |
| **EBV-NETPAYOUT** | Include net payout (buybacks + dividends) | Total return focus |
| **EBV-INDUSTRY** | Sector-specific R&D life | Cross-industry applicability |
| **EBV-SOFTWARE** | Add capitalized SG&A for software firms | Tech-intensive value |

See `docs/ebv_variants.md` for detailed specifications.

---

## 6. Validation Steps

### 6.1 Data Quality Checks

- **Coverage**: What % of Russell 1000 have non-missing EBV components?
- **Negative Books**: What % have negative economic book? How should they be handled?
- **Extreme Values**: Cross-sectional distribution of P/EBV (log scale analysis)

### 6.2 Historical Stability Checks

- **Component Volatility**: How volatile is each EBV component year-to-year?
- **Correlation Analysis**: Correlation matrix of [CommonEquity,并发NetBuybacks, RD_CapitalStock]
- **Time-Series Consistency**: Does EBV have reasonable growth trends?

### 6.3 Backtest Robustness Tests

- **Parameter Sensitivity**: Vary `rd_life` (3, 5, 7, 10 years) - assess performance stability
- **Lag Sensitivity**: Vary `fundamentals_lag_days` (0, 60, 90, 120)
- **Universe Sensitivity**: Test on Russell 2000, international indices
- **Signal Construction**: Winsorized vs non-winsorized; liquidity screen on/off

### 6.IF Interpretability Checks

- **Case Studies**: Manual inspection of EBV for representative firms (e.g., AAPL, MSFT, JNJ, META)
- **Industry Analysis**: EBV vs industry P/B averages
- **Comparative Valuation**: P/EBV vs P/B vs P/E for common value universe crossing

---

## 7. Accounting and Finance Caveats

### 7.1 GAAP vs Economic Book

**Key Insight**: EBV is not "truer" book value; it's a *different construct* that makes alternative modeling assumptions. Trade-offs:

| Aspect | GAAP Book Value | Economic Book Value |
|--------|------------------|---------------------|
| Conservatism | High (immediate expensing) | Lower (capitalization) |
| Comparability | Standardized across firms | Model assumptions create variation |
| Objectivity | Rules-based | Requires subjective parameters (`rd_life`, buyback treatment) |
| Intuitiveness | Familiar to accounting teams | Less familiar, requires explanation |

**Warning**: Always interpret EBV as a *factor input*, not an accounting truth.

### 7.2 Buyback Policy Interpretability

**EBV's buyback adjustment assumes**: All net buybacks are neutral capital returns, not value decisions.

**Reality**: Buybacks can signal:
- Confidence (firm believes shares undervalued)
- Lack of growth opportunities (no better use of cash)
- Earnings per share management (boost ROE by shrinking denominator)

**Recommendation**: Flag firms with high buyback + leverage for separate analysis.

### 7.3 R&D Capitalization Sensitivity

**Key sensitivity**: `rd_life` is a critical parameter.

- **Too short**: Understates R&D asset base; R&D-heavy firms appear overvalued
- **Too long**: Overstates R&D asset base; may over-slow the decay of obsolete R&D

**Rule of thumb**: Calibrate `rd_life` to industry averages (e.g., 7-10 years for pharma, 3-5 years for software).

### 7.4 Capital Structure Neutrality

**EBV does NOT**:
- Adjust for leverage ratios
- Distinguish debt-funded vs cash-funded buybacks
- Account for preferred stock
- Calculate economic equity (market-implied)

**EBV DOES**:
- Adjust the equity base for equity-specific capital decisions
- Keep leverage ratio at GAAP levels

**Implication**: EBV-based signals should be combined with leverage filters in practice.

---

## 8. Implementation Roadmap

### Phase 1: Incremental Improvements (Current Commit)

1. Make EBV computation configurable (dataclass-based settings)
2. Add diagnostics (coverage, negative book counts, quality flags)
3. Add fundamentals lag parameter to backtest
4. Add signal winsorization and liquidity screens
5. Add PIT weight capture and quality checks

### Phase 2: Advanced Variants (Future Work)

1. Industry-specific `rd_life` lookup table
2. Goodwill/intangibles subtraction option
3. Net payout (buyback + dividend) variant
4. Total return benchmarking
5. Sector-neutral portfolio construction

### Phase 3: Production Readiness (Research to Production Gap)

1. Filing-date-aligned fundamentals
2. Restatement handling
3. Transaction cost models
4. Liquidity-aware position sizing
5与我们: Audit logging and reproducibility metadata

---

## 9. References and Related Work

### Academic Literature

1. **Fama-French Value Factors**: Traditional value factors use book-to-market, but do not adjust for R&D or buybacks.
2. **Penman (2011)**: "Accounting for Value" discusses intangible-adjusted valuation.
3. **Lev & Gu (2016)**: "The End of Accounting" argues for intangible-aware valuation.
4. **Novy-Marx (2013)**: "The Other Side of Value" argues for gross profitability as value signal.

### Industry Sources

1. **Damodaran (NYU)**: Intangible asset valuation methods (R&D capitalization).
2. **McKinsey**: "Valuation: Measuring and Managing the Value of Companies" (buyback-adjusted equity).
3. **Bloomberg**: R&D-adjusted fields (`RND_ADJUSTED_*` may exist in some entitlements).

### Alternative Factor Implementations

- **AQR Quality Factor**: Uses intangible adjustments
- **MSCI ESG Indices**: May exclude or adjust capital structure concerns
- **Research Affiliates RAFI**: Economic book value-based fundamental indices

---

## 10. Appendix: Sample Calculations

### 10.1 Example: Hypothetical Tech Firm (Ticker: TECH)

| Year | CommonEquity | Repurchases | Issuance | NetBuybacks | CumNetBuybacks | RDExpense | RDDepreciation | RDDelta | RD_CapStock | EBV |
|------|---------------|-------------|----------|-------------|----------------|-----------|----------------|---------|------------|,-----|-----|
| 2020 | 1000 | -50 | 10 | 40 | 40 | 100 | 0 | 100 | 100 |phone| 1140 |
| 2021 | 1050 | -60 | 5 | 55 | 95 | 120 | 20 | 100 | 200 | 1345 |
| 2022 | 1100 | -70 | 2 | 68 | 163 | 140 | 40 | 100 | 298 | 1561 |

**Assumptions**: `rd_life=5`, straight-line, initial RD_stock assumed 0.

Note: RDDepreciation = RD_stock / rd_life = 200 / 5 = 40 in 2022.

### 10.2 P/EBV Calculation Example

- **Price (2022)**: $150
- **Shares Outstanding (2022)**: 10 million
- **Ebv_per_share**: $1561m / 10m = $156.10
- **P/EBV**: $150 / $156.10 = 0.96

Interpretation: Firm trades at 4% discount to economic book value.

---

## 11. Feedback and Iteration

This deep dive is meant to be iterative. As you test EBV variants and validate results, update this document with:

- Empirical findings (e.g., "EBV-SOFTWARE improved Sharpe by 0.12")
- Parameter sensitivity observations
- Edge cases discovered through backtesting
- Industry-specific insights

**Contact**: Update `docs/economic_book_deep_dive.md` with findings.

---

**Version**: 1.0
**Last Updated**: 2025
**Status**: Initial Release