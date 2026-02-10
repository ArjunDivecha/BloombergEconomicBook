# EBV Variants Specification

This document defines all EBV variants supported by the system, their required Bloomberg fields, sign conventions, and edge case handling.

## Variant Index

| Variant ID | Description | Complexity | Use Case |
|------------|-------------|------------|----------|
| **EBV-STD** | Current: Equity + CumNetBuybacks + Capitalized R&D | Low | Default baseline [Use case: baseline value signal] |
| **EBV-INTANGIBLES** | STD + Goodwill/Intangibles subtraction option | Medium | M&A-adjusted firms |
| **EBV-DECLINING** | STD + Declining-balance R&D amortization (200%) | Medium | Faster R&D decay modeling |
| **EBV-NETPAYOUT** | STD + Net payout (buybacks + dividends) | Low | Total-return neutral equity |
| **EBV-INDUSTRY** | STD + Sector-specific RD life | Medium | Cross-industry value factor |
| **EBV-SOFTWARE** | STD + Capitalized SG&A for GICS 4510 (Software) | High | Tech-intensive value |

---

## Variant 1: EBV-STD (Standard)

### Formula

```
EBV_t = CommonEquity_t + CumNetBuybacks_t + RD_CapitalStock_t
RD_CapitalStock_t = Sum_{i=0}^{rd_life-1} (1 - i/rd_life) * RD_{t-i}
```

### Required Bloomberg Fields

| Concept | Preferred Mnemonic | Backup Mnemonic(s) | Notes |
|---------|-------------------|--------------------|-------|
| Common Equity | `TOT_COMMON_EQY` | `BS_TOT_COMMON_EQUITY` | Balance sheet, positive typically |
| Repurchases | `CF_PURCHSE_OF_COMMN_STOCK` | `CF_PURCHSE_OF_TREASRY_STOCK` | Cash flow, often negative |
| Issuance | `CF_ISSUE_COM_STOCK` | `CF_PROCEEDS_STOCK_ISSUANCE` | Cash flow, typically positive |
| R&D Expense | `IS_RD_EXPEND` | `IS_RESEARCH_AND_DEVELOPMENT` | Income statement |
| Shares Outstanding | `BS_SH_OUT` | `EQY_SH_OUT`, `IS_AVG_NUM_SH_FOR_EPS` | Balance sheet preferred |

### Default Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `rd_life` | 5 | R&D capitalization life (years) |
| `amortization_method` | `"straight_line"` | Alternative: `"declining_balance"` |
| `include_buybacks` | `True` | Add back cumulative net buybacks |
| `adjust_for_dividends` | `False` | Not included in EBV-STD |

### Sign Conventions

- **Repurchase field**: Typically negative; code normalizes to positive via `abs` before net calculation
- **Issuance field**: Typically positive; code normalizes to positive via `abs`
- **NetBuybacks** = `norm_repurchase` - `norm_issuance`
- **CumNetBuybacks**: Cumulative sum over time (can be negative if more issuance than buybacks)

### Edge Cases

1. **Negative Common Equity**: Keep as-is; EBV may be more negative
2. **Missing R&D**: Treat as `0.0` (no intangible adjustment)
3. **Shares Outstanding == 0**: Per-share EBV = NaN
4. **Negative Shares Outstanding**: Raise error (data quality issue)
5. **CumNetBuybacks goes negative**: Keep as-is (indicates net issuance over period)

### Example Output Columns

```
[date, security, COMMON_EQUITY, NET_BUYBACKS, CUM_NET_BUYBACKS,
 RD, RD_CAPITAL_STOCK, ECON_BOOK_VALUE, SHARES_OUT,
 ECON_BOOK_PER_SH, PX_LAST, PX_TO_ECON_BOOK]
```

---

## Variant 2: EBV-INTANGIBLES (Intangibles-Adjusted)

### Formula

```
EBV_t = CommonEquity_t + CumNetBuybacks_t + RD_CapitalStock_t - AdjustedIntangibles_t

where:
AdjustedIntangibles_t = goodwill_t + acquired_intangibles_t - accumulated_amortization_intangibles_t
```

### Additional Required Fields

| Concept | Preferred Mnemonic | Backup Mnemonic(s) |
|---------|-------------------|--------------------|
| Goodwill | `BS_GOODWILL` | `BS_GOODWILL_AND_INTANGIBLE_ASSETS` |
| Acquired Intangibles | `BS_OTHER_INTANGIBLE_ASSETS` | `BS_INTANGIBLE_ASSETS_NET` |
| Intangibles Accum Amortization | `BS_ACCUM_AMORT_INTANGIBLES` | (Optional) |

### Configuration

```python
@dataclass
EBVConfig:
    # ... fields from EBV-STD ...
    include_intangibles_adjustment: bool = True
    intangibles_subtract_method: str = "full"  # "full" or "goodwill_only"
```

### Sign Conventions

- Goodwill and acquired intangibles: Typically positive (asset accounts)
- Accumulated amortization: Typically positive (contra-asset, subtract from intangibles)

### Edge Cases

1. **Missing Intangibles Fields**: Log warning, treat adjustment as 0.0
2. **Negative Intangibles Adjustment**: Raise error (data quality issue)
3. **Intangibles > CommonEquity**: EBV may become negative more frequently

### When to Use This Variant

- Firms with significant M&A history (e.g., tech acquisitions)
- When you want to focus on *internally-generated* intangibles (R&D) rather than acquired ones
- Avoids double-counting intangibles (acquired via M&A + capitalized R&D)

### Example Output Columns

Adds to EBV-STD:
```
[GOODWILL, ACQUIRED_INTANGIBLES, INTANGIBLES_AMORT, ADJUSTED_INTANGIBLES,
 ECON_BOOK_VALUE_INT_ADJ]
```

---

## Variant 3: EBV-DECLINING (Declining-Balance R&D)

### Formula

Instead of straight-line (`1 - i/rd_life`), use declining balance:

```
RD_CapitalStock_t = Sum_{i=0}^{rd_life-1} (1 - d)^i * RD_{t-i}

where:
d = 2 / rd_life  |  # 200% declining-balance factor

Example: if rd_life=5, then d = 0.4
Year 0 R&D: weight = 1.0
Year 1 R&D: weight = 0.6
Year 2 R&D: weight = 0.36
Year 3 R&D: weight = 0.216
Year 4 R&D: weight = 0.13
```

### Comparison: Straight-Line vs Declining-Balance

| Year after spending | Straight-Line weight | Declining-Balance weight |
|---------------------|---------------------|--------------------------|
| 0 | 100% | 100% |
| 1 | 80% | 60% |
| 2 | 60% | 36% |
| 3 | 40% | 22% |
| 4 | 20% | 13% |
| 5 | 0% | 8% |

### Configuration

```python
@dataclass
EBVConfig:
    amortization_method: str = "declining_balance"  # vs "straight_line"
    rd_life: int = 5
    declining_balance_rate: float = 2.0  # multiplier (200% is standard DB rate)
```

### Behavioral Characteristics

- **Front-loads R&D value**: Higher weight to recent R&D
- **Faster decay**: Older R&D contributions decay faster
- **Industry fit**: Better for software/tech where R&D benefits decay quickly

### When to Use This Variant

- Software, technology, and fast-cycle industries
- When you believe R&D benefits have exponential decay profiles
- To reduce "legacy drag" from historical but irrelevant R&D

---

## Variant 4: EBV-NETPAYOUT (Net Payout)

### Formula

```
EBV_t = CommonEquity_t + CumulatedShareholderReturns_t + RD_CapitalStock_t

where:
NetPayout_t = Repurchases_t - Issuance_t + Dividends_t
CumulatedShareholderReturns_t = Sum_{u<=t} NetPayout_u
```

### Additional Required Fields

| Concept | Preferred Mnemonic | Backup Mnemonic(s) |
|---------|-------------------|--------------------|
| Dividends Paid | `DVD_PAID_LAST` | `DVD_HIST_LAST`, `CF_DIVIDENDS_PAID` |
| Dividend Yield (check) | `DVD_YLD` | `EQY_DVD_YLD` |

### Configuration

```python
@dataclass
EBVConfig:
    include_dividends: bool = True
    dividend_normalization: str = "gross"  # "gross" or "per_share_to_total"
```

### Sign Conventions

- **Dividends**: Typically positive cash outflow; treat as reduction to EBV (same as buybacks)
- **NetPayout**: `norm_repurchase - norm_issuance + dividends`

### Edge Cases

1. **Missing Dividends**: Treat as `0.0` (firm pays no dividends)
2. **Dividends > CommonEquity**: Keep EBV negative if appropriate (may indicate distress)
3. **Dividend Reinvestment Plan (DRIP)**: Not modeled; treat as standard dividends

### When to Use This Variant

- **Total-return perspective**: Neutral to all shareholder returns (vs buyback-only)
- **Dividend-paying sectors**: Utilities, REITs (though EBV has limitations for REITs - see below)
- **Income-focused strategies**: When dividend policy matters to capital structure

### REITs Special Handling (Not Implemented in EBV-NETPAYOUT)

**Warning**: REITs distribute earnings as dividends; EBV-NETPAYOUT may not be appropriate for REITs.

---

## Variant 5: EBV-INDUSTRY (Industry-Specific R&D Life)

### Formula

Same as EBV-STD, but `rd_life` varies by GICS sector:

| GICS Sector | Recommended RD Life | Rationale |
|-------------|---------------------|-----------|
| 25 (Information Technology - Software) | 3-4 years | Fast product cycles |
| 25 (Information Technology - Hardware) | 4-5 years | Medium product cycles |
| 45 (Information Technology - IT Services) | 4-6 years | Medium-slow decay |
| 30 (Health Care - Pharmaceuticals) | 8-10 years | Long drug development |
| 30 (Health Care - Biotechnology) | 7-9 years | Clinical trial cycles |
| 35 (Consumer Discretionary - Auto) | 5-7 years | Model cycles |
| 40 (Industrials - Machinery) | 5-7 years | Equipment replacement |
| 50 (Energy - Equipment & Services) | 6-8 years | Project cycles |
| All others | 5 years | Default |

### Additional Required Fields

| Concept | Preferred Mnemonic |
|---------|-------------------|
| GICS Sector Code | `GICS_SECTOR_NAME` or `GICS_SUB_INDUSTRY_NAME` |
| Primary Ticker | `EQY_PRIM_SECURITY_TICKER` (for lookup) |

### Configuration

```python
# Default lookup table
INDUSTRY_RD_LIFE = {
    "Software": 3,
    "Software & Services": 4,
    "Pharmaceuticals": 9,
    "Biotechnology": 8,
    "Automobiles": 6,
    # ... etc ...
    "default": 5
}
```

### Implementation Steps

1. Fetch GICS sector vialoomberg reference data
2. Lookup in `INDUSTRY_RD_LIFE` table
3. Override `rd_life` per sector in computation
4. Log warnings if sector not in lookup table

### Edge Cases

1. **Missing GICS Sector**: Fall back to default `rd_life=5`, log warning
2. **Multiple GICS Classifications**: If historical GICS changes available, use time-varying sector; otherwise use latest
3. **Small industry sample size**: For small samples, consider using broader sector-level RD life

### When to Use This Variant

- **Cross-industry value factors**: Building a multi-sector value signal
- **Research contexts**: Investigating R&D lifecycle heterogeneity
- **Portfolio construction**: Managing sector exposures while using value signal

---

## Variant 6: EBV-SOFTWARE (Software-Specific Variant)

### Formula

```
EBV_t = CommonEquity_t + CumNetBuybacks_t
         + RD_CapitalStock_t (rd_life_software)
         + SG&A_CapitalStock_t (if GICS sector == 4510 Software)

where:
SG&A_CapitalStock_t = Sum_{i=0}^{sga_life-1} (1 - i/sga_life) * SGA_{t-i}
```

### Additional Required Fields

| Concept | Preferred Mnemonic |
|---------|-------------------|
| SG&A Expense | `IS_SGA_EXCL_DILUTED_AMT` or `IS_SALES_GENERAL_ADMIN expense` |
| GICS Sector | `GICS_SECTOR_NAME` or `EQY_PRIM_SECURITY_TICKER` |

### Configuration

```python
@dataclass
EBVConfig:
    capitalize_sga_for_software: bool = True
    sga_capitalization_life: int = 4
    software_gics_filter: List[str] = ["Software", "Technology S Software"]
```

### Sign Conventions

- **SG&A**: Income statement expense; capitalization treats as investment
- **SG&A_CapitalStock**: Similar logic to RD_CapitalStock

### When to Use This Variant

- **Software companies**: Where software development costs may be expensed in SG&A
- **Capitalization of SaaS development**: Ongoing SaaS platform costs treated as investment
- **Intangible-heavy industries**: Beyond R&D alone

### Limitations

- **Expense vs Investment**: SG&A includes true expenses (sales, marketing) alongside potential investments; capitalization may overstate assets
- **Heuristic**: This is a rough proxy; not all software SG&A should be capitalized

---

## Parameter Matrix Summary

| Parameter | EBV-STD | EBV-INTANGIBLES | EBV-DECLINING | EBV-NETPAYOUT | EBV-INDUSTRY | EBV-SOFTWARE |
|-----------|---------|-----------------|---------------|---------------|--------------|--------------|
| `rd_life` | 5 | 5 | 5 | 5 | Variable by sector | 3-4 (software) |
| `amortization_method` | straight_line | straight_line | declining_balance | straight_line | straight_line | straight_line |
| `include_buybacks` | True | True | True | True | True | True |
| `adjust_for_dividends` | False | False | False | True | False | False |
| `include_intangibles_adjustment` | False | True | False | False | False | False |
| `capitalize_sga_for_software` | False | False | False | False | False | True (software only) |
| `industry_specific_rd_life` | False | False | False | False | True | True |

---

## Bloomberg Field Resolution Priority

For all variants, field resolution priority:

1. **Preferred** (hardcoded as first choice)
2. **Discovered** (via `//blp/apiflds` search)
3. **Fallback** (None - raise error)

### Discovery Logic

```python
specs = {
    "common_equity": {
        "query": "total common equity",
        "preferred": ["TOT_COMMON_EQY", "BS_TOT_COMMON_EQUITY"],
        "must": ["common", "equity"],
        "avoid": ["return", "ratio"],
    },
    # ... etc ...
}
```

---

## Quality Flags and Diagnosticsrts

### Per-Row Quality Flags

| Flag | Meaning | Trigger Condition |
|------|---------|-------------------|
| `q_missing_equity` | Common equity missing | `CommonEquity` is NaN |
| `q_shares_zero` | Shares outstanding zero or negative | `SharesOutstanding` <= 0 |
| `q_missing_rd` | R&D data missing | `RD` is NaN |
| `q_extreme_buybacks` | Buybacks > 50% of market cap | `CumNetBuybacks` > `MarketCap * 0.5` |
| `q_intangibles_missing` | Intangibles field missing but variant requires it | Variant=INTANGIBLES, field=NaN |
| `q_dividends_missing` | Dividends missing but variant requires them | Variant=NETPAYOUT, field=NaN |

### Diagnostic Outputs

- **Coverage**: % non-null per component (over universe and time)
- **Negative Book Count**: Count of securities with negative EBV per period
- **Quality Flag Summary**: Count of each quality flag triggered
- **Correlation Matrix**: Correlation of EBV components

---

## Backtest Configuration Matrix

| Variant | Default Backtest Parameters |
|---------|----------------------------|
| EBV-STD | `fundamentals_lag_days=90`, `winsorize_pctiles=[1, 99]`, `min_mkt_cap=500M` |
| EBV-INTANGIBLES | `fundamentals_lag_days=90`, `winsorize_pctiles=[1, 99]`, `min_mkt_cap=500M` |
| EBV-DECLINING | `fundamentals_lag_days=90`, `winsorize_pctiles=[1, 99]`, `min_mkt_cap=500M` |
| EBV-NETPAYOUT | `fundamentals_lag_days=90`, `winsorize_pctiles=[1, 99]`, `min_mkt_cap=500M` |
| EBV-INDUSTRY | `fundamentals_lag_days=90`, `winsorize_pctiles=[.5, 99.5]`, `min_mkt_cap=500M` |
| EBV-SOFTWARE | `fundamentals_lag_days=90`, `winsorize_pctiles=[1, 99]`, `min_mkt_cap=500M`, sector_filter=Software |

---

## Selecting a Variant: Decision Tree

```
Are you building:
├─ Standard value factor? 
│  └─ Use EBV-STD
├─ Tech-heavy portfolio? 
│  ├─ Software-focused? → EBV-SOFTWARE
│  └─ General tech? → EBV-DECLINING (rd_life=4)
├─ M&A-sensitive analysis?
│  └─ Use EBV-INTANGIBLES
├─ Total return focus?
│  └─ Use EBV-NETPAYOUT
├─ Cross-industry application?
│  └─ Use EBV-INDUSTRY
└─ Research restless experimentation? 
   └─ Test all variants + ensemble
```

---

## References

- Bloom (2009): "The Impact of Uncertainty Shocks" - R&D productivity life cycles
- Hall & Jaffe (2001): "Measuring the Returns to R&D" - R&D capital stock depreciation
- Lev (2001): "Intangibles" - Comprehensive intangible asset accounting
- Bloomberg API Documentation: `//blp/refdata` and `//blp/apiflds`

---

**Version**: 1.0
**Last Updated**: 2025
**Status**: Initial Release