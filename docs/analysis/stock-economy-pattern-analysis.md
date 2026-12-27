# Obsidian Explorer Stock Economy: Pattern Analysis

**Date:** 2026-09-08 · **Snapshot:** 2026-09-08 08:07 UTC

All figures come from **read-only** queries against the production database
(`mode=ro`, no writes). Data windows:

| Source | Coverage | Notes |
|---|---|---|
| `stock_price_history` | 2026-03-01 → 2026-08-06 (10,474 rows) | ~daily deep backfill |
| `stock_prices` | 2026-08-06 → 2026-09-08 (969,687 rows) | ~60s sweeps |
| `stock_trade_feed` | 2026-08-10 → 2026-09-08 (7,446,438 rows) | best-effort rolling feed, ~260k rows/day |
| `earnings_reports` | 2026-03 → 2026-09-05 (130 rows) | one report/symbol/day, 16:00 UTC |

Anything sourced from the trade feed covers **29 days only** and inherits that
feed's known gaps. The earnings event study is **n = 19–21**, a single rotation
cycle. Treat magnitudes as indicative of direction and order of magnitude, not
as precise estimates.

---

##  Correction to a stated premise: trade direction

A separate analysis (and `db.py` itself) assumed *"canonical trader direction =
`sign(price_after − price)`; ignore the `side` column."* **That is backwards for
every AI persona.** The `side` column is the true direction. Verified directly
against the live DB:

| Test (economically unambiguous) | Result | Reading |
|---|---|---|
| Does `price_after` chain row-to-row? | consecutive Δ ≈ 0.06% | `price_after` is the true mid series |
| Does `price` chain? | consecutive Δ ≈ 0.33%, bimodal | `price` is an execution/quote price, not the mid |
| `short_open` (must push mid **down**) | chained mid move **−1.58%**; `side` = sell | `side` correct |
| `short_close` (must push mid **up**) | chained mid move **+1.60%**; `side` = buy | `side` correct |
| `apexCapital` `side=buy`, large qty | chained **+0.04%**; raw `price_after−price` **−0.28%** (100% negative) | `side` correct; raw gap **inverted** |
| `noise` `side=buy` / `side=sell` | chained **+0.070%** / **−0.070%** | `side` correct |
| player `side=buy` / `sell` | chained **+1.62%** / **−1.69%**; raw gap agrees | player rows: both agree |

The raw `price → price_after` gap is a near-constant **±0.25–0.29%
execution-slippage figure whose sign is the inverse of the trade direction** for
AI rows. Any code path deriving direction from `sign(price_after − price)` therefore
has a latent sign flip for AI personas; the fix is to use `side`. (It does
happen to agree with `side` ~96% of the time on player rows.)

Every directional number below uses `side`.

---

## 1. Price behavior per stock & sector

Merged daily closes (backfill + live tail), 139 trading days 2026-03-01 →
2026-09-08. `ann. vol` = daily-return stdev over the last 30 days × √365.
`%rng` = position in the five-month range. `R²` = fit of a log-linear trend
(high = clean trend, ~0 = range-bound).

| Sym | Sector | 5-mo | 30d Δ | 7d Δ | Last | %rng | ann. vol | R² |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| MUZO | gem_mining | +1203% | +4.3 | −13.2 | 647.34 | 86% | 82% | 0.72 |
| DMND | gem_mining | +1163% | −16.4 | −1.3 | 1864.93 | 79% | 78% | 0.62 |
| SAFR | gem_mining | +1163% | +12.9 | +7.4 | 373.14 | 77% | 81% | 0.56 |
| CRPT | tech_exchange | +1078% | +5.6 | −3.1 | 177.78 | 77% | 74% | 0.70 |
| AMBR | gem_mining | +1058% | −11.0 | −15.8 | 844.76 | 64% | 78% | 0.60 |
| SOCA | tech_exchange | +944% | +18.6 | −7.0 | 208.67 | 89% | 75% | **0.74** |
| GEMX | tech_exchange | +714% | +19.5 | +10.1 | 1757.08 | 80% | 78% | 0.39 |
| AUCT | luxury_retail | +538% | −25.7 | −3.6 | 255.45 | 59% | 77% | 0.64 |
| DBAY | luxury_retail | +247% | +16.4 | +13.9 | 1678.64 | 44% | 76% | 0.19 |
| HOUS | house_universe | +118% | −13.1 | +1.0 | 714.04 | 56% | 81% | 0.48 |
| NEWZ | tech_exchange | +105% | +10.9 | +4.4 | 153.75 | 91% | 75% | 0.65 |
| OBSD | tech_exchange | +11% | +12.7 | +3.5 | 8.85 | 25% | 85% | 0.15 |
| GLSS | luxury_retail | +3.3% | +11.0 | +9.8 | 66.26 | 83% | 79% | **0.00** |
| DUST | house_universe | −11% | −2.6 | −1.1 | 0.0455 | 21% | **313%** | 0.03 |
| WNST | precious_metals | −51% | −5.5 | −5.2 | 236.51 | 7% | 77% | **0.85** |
| SYNX | tech_exchange | −54% | −1.4 | −0.5 | 0.0419 | 9% | **426%** | 0.02 |
| VNTR | gem_mining | −62% | −7.9 | +10.6 | 0.0510 | 8% | **688%** | 0.53 |
| SLVR | precious_metals | −72% | +6.5 | +3.4 | 32.26 | 4% | 97% | 0.61 |
| GOLD | precious_metals | −75% | +2.9 | +1.6 | 63.69 | **3%** | 116% | 0.58 |
| SHFT | luxury_retail | −81% | +75.9 | −19.1 | 0.0466 | 11% | **1225%** | 0.52 |
| PAWN | luxury_retail | −82% | −57.4 | −29.1 | 0.1070 | 12% | **856%** | 0.12 |

- **gem_mining** was the 5-month engine (+1058–1203% on the four majors; VNTR the
  penny outlier) but the worst 30-day tape (AMBR −22.9%, DMND −20.2% raw 30d
  return) - it single-handedly caused the index's −6.5%.
- **tech_exchange** is bifurcated: CRPT/SOCA/GEMX +700–1080%, OBSD/NEWZ
  flat-to-modest, SYNX −54%.
- **luxury_retail** is fully bifurcated: DBAY/AUCT up hundreds of %, PAWN/SHFT
  down 80%+, **GLSS dead flat** (R² = 0.001 over 139 days - the cleanest
  range-bound name in the market).
- **precious_metals** is the only uniformly negative sector: GOLD −74%, SLVR
  −72%, WNST −51%, all in the bottom 7% of their five-month range.
- **Two volatility classes.** The 16 "dollar" stocks cluster at 74–116%
  annualized. The 5 sub-$0.15 "penny" names (DUST, VNTR, PAWN, SHFT, SYNX) run
  313–1225% - genuine 3–6× higher realized volatility, not a quantization
  artifact (4dp prices give <0.5% quantization even on PAWN at 0.107).
- **Trending vs range-bound.** Highest log-trend R²: WNST 0.85 (straight-line
  decliner), SOCA 0.74, MUZO 0.72, CRPT 0.70. Lowest: GLSS 0.001, SYNX 0.02,
  DUST 0.03, PAWN 0.12, OBSD 0.15, DBAY 0.19 - random-walk / range names.

---

## 2. Market microstructure: how price actually moves

### The core mechanic

Two quantities are conflated by the column names:

1. **Execution slippage** `(price_after − price) / price`. Near-constant,
   uniformly distributed on ±[0.250%, 0.291%], independent of quantity, persona
   and symbol. Its sign is the *inverse* of the trader's direction. This is a
   spread/fill figure, not impact.
2. **True mid impact** - the chained `price_after` series. Stdev ≈ 0.089% per
   trade (AMBR, 14,517 trades). This is what scales with size.

### The impact law

`mid move % ≈ 1.0 × (quantity / outstanding_shares) × 100` - roughly linear,
mildly concave above ~1% participation. **No persona premium**: a small bot and
a large institution pay the same slope; participation rate is the only input.
Holds across 10 symbols, 3 orders of price magnitude and 10 personas (high
confidence). The only systematic deviation is at tiny sizes (<0.03% of shares),
where `noise`/`dayTrader` get 2–3× more move per share than the law predicts -
a small floor.

> **Update, 2026-12-27:** this no longer holds at 1.0. In the 20 largest trades
> of the current window, all but one moved the price 1.6 to 2.6 times their share
> of the float (the exception, a GOLD short, moved it 0.4 times), and the health
> page's `impact.law_slope` check is in breach. Everything below describes the
> September data.

**Corollary:** any single-trade mid move above ~0.3% is a player or short event,
never AI. An order under ~0.02% of float is essentially free.

### The noise/dayTrader oscillator

~271k `noise` + `dayTrader` trades/day market-wide (~7.3/min combined per
symbol). Direction is near-coin-flip and stable for five weeks: `noise`
50.4–50.6% buy, `dayTrader` 49.7–50.1% buy. Together they are **88.8% of all
gross price impact** (Sep 1–8). Because their imbalance is tiny and their
per-trade impact is ~0.05–0.07%, they produce the random-walk texture (hourly
stdev 0.9–1.6% for dollar stocks) but very little drift. Each fill stamps a
near-constant ±0.27% slip regardless of size - a random walk with a pull toward
a level the game maintains independently of the order book. A 0.5–1% player
displacement is washed out in ~2 minutes; the apparent "overshoot" afterwards is
drift, not a punitive response.

### The restoring force

Hourly lag-1 return autocorrelation over 746 hourly bars:

- **Negative for 16 of 21 names**, −0.094 (DUST) to **−0.291 (OBSD)**; median ≈
  −0.195. Typical dollar stocks: CRPT −0.267, AMBR −0.236, DBAY −0.235, DMND
  −0.235, NEWZ −0.233, WNST −0.205, SAFR −0.205, SOCA −0.177.
- **Positive for the trending penny cohort**: SHFT **+0.462**, VNTR +0.209, PAWN
  +0.085, SYNX +0.075.

Same result from a z-score of price vs its trailing-24h mean predicting the next
6h return (negative for 17/21). Directly confirmed in the bot flow: AMBR's daily
`side=buy` fraction alternates almost mechanically between ~46% and ~54% day over
day - a ~54% buy-day follows a down day, a ~46% sell-day follows an up day. The
`meanReversion` and `fundamentalist` personas visibly raise their buy-share into
weakness.

### Spread, liquidity, token reserve

Across **all 969,687 sweeps: zero liquidity warnings, zero liquidity criticals,
zero token-reserve warnings, zero token-reserve criticals - for every one of the
21 names.** These flags have never fired. 19 of 21 report `liquidity_percent` and
`token_reserve_percent` pinned at exactly 100.0 and `spread` at exactly 0.2,
every sweep, no variance.

Two are structurally different - and **quote-broken**:

| | liquidity_percent | spread (min/avg/max) | current quote |
|---|---|---|---|
| **GLSS** | 160–199 | 0.40 / 144 / 538 | bid 24.69 / ask 107.83 vs 66.26 mid (**125% wide**) |
| **NEWZ** | 219–272 | 0.40 / 71 / 352 | bid 106.82 / ask 200.67 vs 153.75 mid (**61% wide**) |

Over-liquid on the metric, untradeable at quote for a taker. Invisible in the
health flags. GLSS is also the flattest, most range-bound name in the market.

---

## 3. AI persona roles

Cadence and net bias, full feed 2026-08-10 → 2026-09-08 (7.44M rows).
`buy%` uses the corrected `side` signal.

| Persona | ~trades/day | buy% (side) | avg qty | gross-impact share | role |
|---|---:|---|---:|---:|---|
| **noise** | ~126,000 | 50.4–50.6 | 279k | **58.0%** | neutral oscillator, dominant volume |
| **dayTrader** | ~90,000 | 49.7–50.1 | 202k | **30.8%** | neutral oscillator |
| **meanReversion** | ~21,000 | **63–86** (drifts up into weakness) | ~50k | 1.9% | buy-tilted stabiliser |
| **fundamentalist** | ~9,000 | **66–97** (drifts) | 15,000 (tight) | 0.10% | buy-tilted, negligible size |
| **apexCapital** | ~4,300 | 44–55 | 260k | 3.1% | two-sided, largest genuine directional bot |
| **market_maker** | ~4,800 | 43–78 (unstable) | **exactly 500** | 0.05% | token presence, no real impact |
| **ashfordPartners** | ~2,000 | **0.0 - sells only, always** | ~215k | 1.3% | **the market's structural seller** |
| **selaPartners** | ~1,800 | 45–57 | 471k (largest AI clip) | 1.8% | two-sided, biggest AI size |
| **clarityCapital** | ~700 | **96–100 buy** | ~80k | 0.05% | structural buyer, tiny |
| **earnings** | ~700 (bursty) | 12–75 | ~35k | 0.13% | fires around 16:00 UTC releases |
| **momentum** | ~450 | 39–54 | 27,300 (tight) | 0.12% | genuine momentum bot, negligible size |
| **liquidation** | ~1 | buy | 40.7M | 0.02% | forced short covering, 24 events total |

### Net signed flow, Sep 1–8, summed across all 21 stocks (pct-of-float; + = net buying)

```
noise            +395.9      ashfordPartners  -1277.5   ← single largest net force in the market
meanReversion    +300.5      short_open        -475.3
selaPartners     +237.7      market_maker        -6.5
short_close      +465.6      momentum            -0.2
dayTrader         +72.3      -------------------------
earnings          +42.1      MARKET NET          -92.9
apexCapital       +38.5      (≈ -4.4 pct-of-float per stock over 8 days,
fundamentalist    +34.2       consistent with the observed mild decline)
clarityCapital    +30.6
player            +28.8
liquidation       +20.3
```

**`ashfordPartners` is the market's persistent net seller and by far the largest
single directional force.** 0.0% buy in every weekly bucket - 39,900+ consecutive
sell orders averaging 215k shares, no exceptions. It is roughly what holds the
aggregate down against `noise` + `meanReversion` + `selaPartners` buying.

**Drift Aug → Sep.** The oscillator pair is perfectly stable (noise 50.75 →
50.58 → 49.88 → 50.25 → 50.36 → 50.99% buy). Real drift is in the stabilisers:
`meanReversion` buy-share swung 67 → 66 → 75 → **86** → 63 → 76%, `fundamentalist`
76 → 71 → 82 → **94** → 66 → **97%** - they buy harder the more depressed the
market is. `market_maker` flipped from 74–78% buy in August to 42–43% in
September. `ashfordPartners` and `clarityCapital` never drift.

**Diurnal.** The market runs flat 24/7 - hourly trade count varies only ±3%. Two
effects: (1) an **earnings burst at exactly 16:00 UTC** (`earnings`-type trades
jump to 1,606 at hour 16 vs ~200–400 elsewhere; all 130 reports release at
16:00); (2) a weak overnight buy tilt (market-wide `side=buy` ~53% at 00–06 UTC
vs ~52% at 15–23 UTC - statistically overwhelming at n≈153k/hour, economically
~0.02%/hour). `meanReversion` is the one persona with a real diurnal shape
(~13–14k trades/hour at 02:00–09:00 UTC vs ~10.5–11.6k at 15:00–20:00).

---

## 4. Cross-sectional structure

**Hourly returns (505 bars, 2026-08-18 → 2026-09-08): essentially no common factor.**

- Average pairwise correlation **+0.009**; full range −0.14 to +0.26.
- Largest hourly pairs are all in the penny cohort: DUST–PAWN +0.26, SYNX–VNTR
  +0.19, SHFT–VNTR +0.17.
- Correlation with an equal-weight index is just the penny stocks' variance
  dominating: DUST +0.53, VNTR +0.51, PAWN +0.51, vs +0.05–0.20 for every dollar
  stock.

**Daily returns (139 days): a faint sector factor, nothing more.**

- Average pairwise **+0.022**. Intra-sector average **+0.055** (39 pairs) vs
  inter-sector **+0.014**.
- Strongest positives are all gem-complex: AMBR–SAFR **+0.49**, AMBR–GEMX +0.43,
  AMBR–MUZO +0.32, GEMX–SAFR +0.30, DBAY–MUZO +0.31. AUCT–WNST +0.30 is the only
  strong cross-sector pair.
- **GOLD is the market's contrarian asset** - negative against 16 of 20 peers
  (GOLD–NEWZ −0.25, GOLD–MUZO −0.21, GOLD–AMBR −0.19), while GOLD–SOCA is +0.29.
  The closest thing to a hedge here.

**Lead–lag: none.** Of 420 directed hourly pairs at lag 1, exactly one exceeded
|0.15| (CRPT → SAFR −0.186) - consistent with chance. No exploitable lead–lag
structure at hourly resolution.

---

## 5. Volatility regimes & anomalies

Hourly-return stdev in five consecutive 7-day blocks (Aug 06 → Sep 08), %/hour:

| Sym | wk0 | wk1 | wk2 | wk3 | wk4 | read |
|---|---:|---:|---:|---:|---:|---|
| AMBR | 1.170 | 1.474 | 1.136 | 1.163 | 0.927 | cooling |
| GEMX | 1.296 | 1.232 | 1.352 | 1.115 | 0.997 | cooling |
| DMND | 1.462 | 1.366 | 1.176 | 1.296 | 1.004 | cooling |
| MUZO | 1.129 | 1.238 | 1.043 | 0.935 | 0.947 | calmest name |
| AUCT | 1.198 | 1.073 | 1.187 | 1.201 | **1.530** | heating |
| SOCA | 1.096 | 1.160 | 1.418 | 1.474 | **1.610** | heating steadily |
| OBSD | 1.148 | 1.449 | 1.348 | 1.271 | **1.513** | heating |
| GOLD | 1.374 | 1.270 | 1.296 | 1.292 | 1.492 | mildly heating |
| DBAY | 1.199 | 1.299 | **1.648** | 1.507 | 1.364 | peaked wk2 |
| GLSS | 1.333 | 1.220 | 1.498 | **1.633** | 1.313 | peaked wk3 |
| PAWN | **6.011** | 3.574 | 4.019 | 3.614 | 3.248 | collapse then decay |
| DUST | 2.560 | 3.330 | **4.407** | 3.263 | 3.545 | elevated |
| SYNX | 3.636 | **4.336** | 3.964 | 3.466 | 3.594 | elevated |
| SHFT | 3.455 | 3.553 | 3.788 | **3.995** | 3.138 | elevated |
| VNTR | 3.197 | 3.595 | 3.482 | 3.453 | 3.148 | elevated, flat |

**No market-wide regime shift over the five weeks.** Dollar stocks are all
0.93–1.65%/hr with mild individual drift; the penny cohort is a permanently
separate 3.1–6.0%/hr regime. Using `db.py`'s `VOLATILITY_TURBULENT_RATIO = 1.5`
on recent-24h vs 30-day baseline, no name classifies turbulent right now.

**Anomalies and their causes - overwhelmingly earnings and player/short whales,
never AI persona activity** (the four institutional personas never produced a
move above ~0.6%):

| Event | Move | Cause |
|---|---|---|
| PAWN, 2026-08-24 | **+52.2%** in 24h pre-earnings, then **−33.0%** in 24h after | run-up on a +32.2% EPS surprise, then full round-trip |
| SHFT, 2026-08-26 | −29.4% pre, **+59.6%** at +24h, **−28.9%** at +72h | +23.3% surprise; whipsaw |
| VNTR, 2026-08-13 | −15.5% pre, −22.6% at +6h, **+20.6%** at +24h | −22.6% surprise; V-shaped |
| SYNX, 2026-08-20 | +14.7% pre, **−27.4%** at +72h | −49.2% surprise; cleanest sustained post-earnings drift |
| DUST, 2026-08-27 | **+26.6% in 1 hour** at release | best 1-hour earnings reaction observed |
| AMBR, 2026-09-06 23:47 | −2.41% instant | single `player` sell (one large account), 1,637,000 shares (1.64% of float), $1.37bn |
| SAFR, 2026-08-11 14:01 | **−14.24% instant** | `short_open` by one player, 4,962,900 shares (4.96% of float), $1.68bn - largest single price impact in the entire feed |

---

## 6. Earnings

**Structure.** 130 reports, all `status='released'`, all at **exactly 16:00
UTC**, one symbol per day, cycling all 21 symbols on a ~21-day rotation.
**`dividend_action` is NULL on all 130 rows**; `dividend_yield_before/after` are
NULL on all 130. Only DBAY, WNST, GEMX carry a yield at all, static at **0.18**.
The other 18 are 0.0.

**Event study**, 21 releases with fine-grained price coverage (2026-08-09 →
2026-09-05). Surprise = `eps / eps_previous − 1` (n=19; NEWZ and DUST had
negative prior EPS and are excluded from surprise stats).

| Horizon | corr(EPS surprise, return) | neg-surprise mean (n=11) | pos-surprise mean (n=8) |
|---|---|---|---|
| **+1 hour** | **+0.535** | **−2.63%** | **+0.15%** |
| +24 hours | +0.097 | +0.78% | +4.44% |

- **The +1h reaction is real, asymmetric and negative-skewed.** All six worst
  misses produced a negative first hour: OBSD (−66.7% surprise) −7.27%, SYNX
  (−49.2%) −7.38%, GLSS (−46.4%) −6.13%, GEMX (−19.6%) −4.19%, VNTR (−22.6%)
  −4.31%, DBAY (−40.5%) −1.05%. Good news barely moves (+0.15% average).
- **By +24h the signal is gone and partly reverses** - the mean 24h return for
  *negative* surprises is +0.78%. The −2.63% first-hour drop is largely
  round-tripped within a day. Only SYNX showed genuine persistent drift (−13.4%
  at +24h, −27.4% at +72h).
- **Volume does not react.** Trade counts in the 24h after vs 24h before: mean
  ratio **0.95**, range 0.84–1.10 across 20 events. The only volume signature is
  the `earnings` trader_type itself (1,606 trades at hour 16 vs ~350 baseline).

*Caveat: n = 19–21 usable events, single cycle. The +1h effect is credible
(consistent sign on all six large misses); the magnitude is not precise.*

---

## 7. Market situation & sentiment report: 2026-09-08 08:07 UTC

> **Verdict: Mildly bearish, mid-cycle consolidation after a parabolic run.**
> Volatility normal-to-cooling in large caps. Liquidity is perfect and has never
> been stressed. Short interest is light, flat and fully hedged. Breadth is split
> down the middle and market cap is down 6.5% in a month. Not a top, not a crash
> - a market digesting a five-month melt-up, with the AI's structural seller
> currently outweighing its structural buyers.

**Direction & breadth (30 days).** Total market cap **$841bn → $787bn, −6.5%**.
Advancers vs decliners 30d: **12 up, 9 down**. Above their 30-day mean: **12 of
21 (57%)**. 7-day: 12 up, 9 down - no acceleration. Leaders (vs 30d mean): SHFT
+41.8%, GEMX +17.1%, DBAY +16.9%, VNTR +11.4%, SAFR +10.9%. Laggards: PAWN
−33.9%, AUCT −19.5%, AMBR −15.1%, SYNX −14.2%, HOUS −7.1%, DMND −6.9%. The cap
decline is concentrated in the two heaviest names (DMND −20.2%/30d at $185bn cap,
AMBR −22.9% at $85bn); GEMX (+6.7%, $177bn) partly offsets. **The three largest
names are 57% of total market cap - the index is effectively a gem-complex bet.**

**Momentum: divergent, no market-wide momentum.** 11 of 21 names show a clean
log-linear 5-month trend (R² > 0.5) pointing both ways: MUZO/CRPT/SOCA/AMBR/SAFR/
DMND up +1.4 to +2.2%/day; WNST (R² 0.85)/GOLD/SLVR/SHFT/VNTR down −0.6 to
−1.5%/day. At hourly frequency the market is *anti*-momentum (16/21 mean-revert).

**Volatility regime: CALM-TO-NORMAL, cooling in large caps.** 16 dollar stocks
0.93–1.61%/hr in the latest week; none flag turbulent. The three largest caps
are all cooling (AMBR 1.170 → 0.927, GEMX 1.296 → 0.997, DMND 1.462 → 1.004).
Heating: SOCA, AUCT, OBSD, GOLD. Penny cohort permanently 3.1–3.6%/hr.

**Liquidity health: PERFECT - 0 of 21 in warning or critical, ever** (969,687
sweeps). Only exceptions GLSS and NEWZ, and they are *over*-liquid, not stressed
- but quote 125% / 61% effective spreads and are **effectively untradeable at
quote for a taker**. That is invisible in the health flags.

**Short-interest posture: LIGHT, FLAT, BALANCED - no directional signal.** 1,247
opens vs 1,177 closes over 29 days, ~43 vs ~41/day, closes tracking opens. 24
liquidations in 29 days (11 on 2026-08-12, only 5 in September). Net posture
neutral: players are net long by trade count in all 21 names while running a
flat, fully-covered short book. No crowded short to squeeze.

**Valuation snapshot.** Total market cap **$787bn**, −6.5%/30d, 74% in the top
five names (DMND $185.4bn, GEMX $176.9bn, AMBR $84.8bn, HOUS $71.5bn, DBAY
$67.5bn). Bottom five under $0.3bn combined. Dividends: 3 payers at a static 0.18
(DBAY, WNST, GEMX), 18 at zero, no dividend action ever recorded - **yield is not
a live lever.**

### Bull / bear by sector

| Sector | Read | Basis |
|---|---|---|
| **tech_exchange** | **BULLISH** | 5 of 6 above 30d mean (GEMX +17.1, OBSD +7.1, NEWZ +6.7, SOCA +2.6); best 30d returns (SOCA +22.8, OBSD +18.1, SYNX +14.2, CRPT +7.9); GEMX the only mega-cap advancing. Only SYNX drags. |
| **luxury_retail** | **SPLIT / high-dispersion** | DBAY +16.9 and SHFT +41.8 vs mean against PAWN −33.9 and AUCT −19.5. Widest dispersion of any sector. GLSS inert (R² 0.001). Stock-picking, not a sector bet. |
| **precious_metals** | **BEARISH but bottoming** | Worst 5-mo cohort (GOLD −74%, SLVR −72%, WNST −51%), all in bottom 7% of range. But 30d turning: SLVR +6.5%, GOLD +2.9%, both above their 30d means. WNST still bleeding (R² 0.85 down-trend). |
| **gem_mining** | **BEARISH near-term, structurally strongest** | +1058–1203% over 5 mo, but 30d ugly: AMBR −22.9%, DMND −20.2%, both the biggest caps. SAFR (+10.9 vs mean) and MUZO/VNTR hold up. This sector caused the index's −6.5%. |
| **house_universe** | **NEUTRAL/WEAK** | HOUS −7.1% vs mean, −0.6%/30d, flat 7d; DUST −5.7% vs mean. Neither trends. |

### Top risks & watch-items

1. **Gem-complex concentration.** DMND + GEMX + AMBR = 57% of total market cap,
   moving independently (AMBR–DMND daily corr +0.06). A single-name drawdown is
   an index event with no diversification offset - and no factor structure to
   absorb it (avg pairwise hourly corr +0.009).
2. **GLSS and NEWZ are quote-broken.** 61% and 125% effective spreads against 0.2
   everywhere else. Any strategy that assumes executable quotes is destroyed on
   these two. The liquidity health flags say nothing.
3. **One concentrated player operator.** Four sequentially-active accounts totalling $69.6bn -
   27% of all player notional - with a demonstrated ability to move a large cap
   2.4% in one clip and to open 2%+ float shorts. Their entries and exits are the
   single largest exogenous risk to any player position.
4. **`ashfordPartners`' one-way sell program.** 39,900+ consecutive sells, zero
   buys, −1,277 pct-of-float net over 8 days. Currently the dominant net force
   and what is holding the market down. If its per-symbol allocation shifts, the
   affected name moves.
5. **Post-parabolic mean reversion.** Six names are +500% to +1200% over five
   months. AMBR (−22.9%) and DMND (−20.2%) have already started giving it back.
   MUZO (86% of 5-mo range), SOCA (89%), NEWZ (91%), GEMX (80%) sit near highs
   with no cushion.
6. **Penny-cohort volatility.** DUST/VNTR/PAWN/SHFT/SYNX run 313–1225% annualized
   and are the only names with positive autocorrelation - they trend hard in both
   directions. PAWN is −82%/5-mo and −47.7%/30d with no floor.
7. **Earnings first-hour gap risk.** Predictable timing (16:00 UTC daily
   rotation) but a −2.63% average one-hour drop on a bad print (up to −7.4%), up
   to +26.6% on a good one. Holding through a known release is an uncompensated
   coin flip that largely round-trips within 24h.

---

## Data caveats

- **The trade-direction correction (top of this document) is the most important
  caveat.** Any earlier analysis using `sign(price_after − price)` as AI/`player`
  direction has the sign backwards for AI rows.
- `stock_trade_feed` is best-effort from a rolling endpoint and can miss trades;
  per-day counts are stable (~260k) but completeness is not guaranteed. All
  feed-derived shares are approximate.
- `stock_price_history` (Mar 1 – Aug 6) is ~daily and coarse; `stock_prices`
  (Aug 6 onward) is ~60s. Merged daily-close series mix the two tiers - pre-Aug-06
  daily volatility is understated by an unknown factor. Section 5's weekly
  volatility uses only the uniform live tier.
- Everything from the trade feed covers **29 days only** (2026-08-10 onward):
  persona drift, player flow, short interest, impact modelling, earnings study.
- The earnings event study has **n = 19–21** events, one rotation cycle.
- Correlations use 505 hourly bars (21 days) and 138 daily returns (139 days).
- The impact law was fit on 10 of 21 symbols over 2 days (290k trades) and
  validated on 8 symbols over 5 days; not fit on the full universe.
- Market-cap figures for the mid-caps in the visual companion's risk/return
  chart are bucketed tiers, not exact values.
- No writes were performed; all queries used `mode=ro` with `busy_timeout`.
