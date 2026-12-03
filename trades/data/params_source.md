MULTI-ASSET TRADE-BREAK TEST BOOK — PARAMETER BLOCK (synthetic, v1.0)

CALENDAR AND REFERENCE

Baseline close: 24 Nov 2026 (Tuesday), snapshot 17:00 New York / 22:00 London.
Window: 25, 27, 30 Nov and 1, 2, 3, 4 Dec 2026 — seven US sessions. 26 Nov is the US Thanksgiving holiday (no cash-equity, listed-derivative or USD swap-reset session); 27 Nov is a 13:00 ET half-day. FX quotes through both, with materially thinner depth on 26–27 Nov.
Price convention: all "baseline" figures are 24 Nov closes/settles; all "start" ranges are the window-open band on 25 Nov.
Currency: USD for P&L and limits; instrument notionals in local/base units as stated.

1. CASH EQUITIES (four lines, all fictional)

EQ1 AXNH — Axenholt Materials — sector Materials — baseline 46.80 — start range 44.00–49.50 — annual vol 26–34% — beta to index 1.10–1.30 — dividend payer, see below.
EQ2 BRVQ — Brivaneq Health — sector Health Care — baseline 88.20 — start range 82.00–93.00 — annual vol 22–28% — beta 0.70–0.90.
EQ3 CSDR — Casterdune Retail — sector Consumer Discretionary — baseline 24.60 — start range 22.50–27.00 — annual vol 32–42% — beta 1.20–1.45.
EQ4 DWNF — Dwinnfell Semiconductor — sector Information Technology — baseline 148.50 (pre-split) — start range 132.00–158.00 — annual vol 34–46% — beta 1.30–1.60.

EQ4 corporate action: 2-for-1 split, announced 5 Nov 2026, ex-date 1 Dec 2026, record 2 Dec 2026, distribution 4 Dec 2026. Adjustment factor 0.500000, post-split reference 74.25, post-split start range 66.00–79.00. Quantity doubles, cost basis halves; odd-lot and fractional-share rounding is a deliberate break source.
EQ1 corporate action: cash dividend 0.44–0.52 USD per share (regular quarterly, ~3.8–4.4% annualised), ex-date 30 Nov 2026, record 1 Dec 2026, pay date 4 Dec 2026. Expected ex-day price drop 0.94–1.11%; dividend receivable 0.44–0.52 per share × position.

2. INDEX, FUTURES AND OPTION (all fictional)

IDX — Meridian Composite Index — 400-name, free-float market-cap weighted, base 1,000 at 31 Dec 2015. Baseline close 4,996.40 (level range near 5,000: 4,950–5,050). Index annual vol 13–16%; 30-day implied 14.5%; dividend yield 1.7–1.9%. Beta reference = 1.00 by construction.

FUT-DEC26 — future on IDX, expiry 18 Dec 2026, multiplier 50 USD per index point, tick 0.25 pt = 12.50 USD. Baseline settle 5,003.00, basis +6.6 pt vs cash. Notional 250,150 USD per contract. Daily settle vol 12–16 bp of notional; intraday range 0.6–1.2%.
FUT-MAR27 — future on IDX, expiry 19 Mar 2027, multiplier 50, tick 0.25 pt. Baseline settle 5,031.00, basis +28.0 pt vs DEC26 (≈2.24% annualised carry = short rate 3.8% minus dividend yield 1.8%). Notional 251,550 USD per contract.

OPT-DEC26-5050C — European call on FUT-DEC26, strike 5,050, expiry 18 Dec 2026 (same day as the future), cash-settled into the future, multiplier 50, premium quoted in index points. Implied vol range 0.15–0.25, baseline 0.175–0.185. Baseline premium 68–76 pt (mid 72 pt ≈ 3,600 USD per contract). Delta 0.42–0.48, vega ≈ 5.0 pt ≈ 250 USD per vol point per contract, theta ≈ −1.8 pt/day. Strike notional 252,500 USD per contract.

3. FX FORWARDS (USD per base, fictional but internally consistent)

FX-EURUSD-1M — EURUSD outright forward, value date 30 Dec 2026 (after 7 Dec). Spot anchor 1.1293; forward level 1.1308 (+15 pt: USD rate 3.8% above EUR 2.0%). Window band 1.1120–1.1480. Daily vol 0.35–0.50% (≈40–56 pips). Notional 15–60m EUR.
FX-GBPUSD-2M — GBPUSD outright forward, value date 29 Jan 2027. Spot anchor 1.3172; forward level 1.3165 (−7 pt, rate differential ≈ flat). Window band 1.2960–1.3380. Daily vol 0.40–0.60% (≈53–79 pips). Notional 10–40m GBP.
FX-AUDUSD-1M — AUDUSD outright forward, value date 30 Dec 2026. Spot anchor 0.6584; forward level 0.6558 (−26 pt: AUD rate 3.3% below USD 3.8%). Window band 0.6420–0.6740. Daily vol 0.55–0.75% (≈36–49 pips). Notional 10–30m AUD.

4. USD SWAPS (SOFR OIS, fictional tickets)

Par yield ranges over the window: 2Y 3.18–3.42% (baseline 3.30), 5Y 3.38–3.62% (baseline 3.48), 10Y 3.74–4.00% (baseline 3.86).
Daily yield-change vol, 1 sigma: 2Y 5.0–7.0 bp, 5Y 4.5–6.5 bp, 10Y 4.0–6.0 bp.

SWP-A — 5Y pay_fixed, notional 75,000,000, par 3.48%, fixed rate 3.44% (offset −4.0 bp), maturity 30 Nov 2031, quarterly EOM schedule, next floating reset 30 Nov 2026 (in window), then 28 Feb 2027; SOFR compounded in arrears, act/360, mod-following. DV01 ≈ 34,500 USD/bp.
SWP-B — 2Y receive_fixed, notional 40,000,000, par 3.30%, fixed rate 3.36% (offset +6.0 bp), maturity 2 Dec 2028, quarterly on the 2nd, next floating reset 2 Dec 2026 (in window), then 2 Mar 2027. DV01 ≈ 7,700 USD/bp.
SWP-C — 10Y receive_fixed, notional 60,000,000, par 3.86%, fixed rate 3.91% (offset +5.0 bp), maturity 27 Nov 2036, quarterly on the 27th, next floating reset 27 Nov 2026 (in window, half-day), then 27 Feb 2027. DV01 ≈ 49,800 USD/bp.

Reset count inside 25 Nov–4 Dec: three (27 Nov, 30 Nov, 2 Dec). Book DV01 ≈ 92,000 USD/bp.
Fixed-rate offset convention: pay_fixed priced at par −6 to 0 bp, receive_fixed at par +1 to +6 bp; anything beyond ±10 bp is treated as a suspected break rather than slippage.

5. COUNTERPARTIES (five, fictional)

CP-01 Halcyon Prime Services — prime broker — settlement USD, EUR — cash-equity PB, stock borrow and financing, FX PB.
CP-02 Northgate Clearing Corporation — central counterparty clearer (listed futures and options) — settlement USD only — daily variation and initial margin in USD.
CP-03 Calderbank Markets Ltd — OTC dealer — settlement USD, GBP — rates swaps and GBP/USD forwards.
CP-04 Verity Mercantile Bank — OTC dealer — settlement USD, EUR, AUD — swaps and AUD/EUR forwards.
CP-05 Sable Ridge Execution Services — clearer and agency broker for cash equities — settlement USD — trade allocation and give-up.

6. BOOKS (three)

BK-01 EQ-LS — Equity Long/Short — cash equities, long and short, gross 60–140% of 250m NAV, net ±30%.
BK-02 IDX-VOL — Index and Volatility — index futures and listed options, delta-equivalent 15–60m, vega 20–90k USD per vol point.
BK-03 MACRO-RF — Macro Rates and FX — USD swaps and G10 FX forwards, DV01 ≤ 120k USD/bp, FX notional ≤ 150m per currency.

7. OPENING POSITION SIZES AND SLIPPAGE

Opening sizes (per line, at window open): cash equity 20,000–450,000 shares, notional 1.5m–30.0m; index future 40–350 contracts per expiry, notional 10.0m–87.5m; listed option 50–400 contracts, premium 0.18m–1.90m; FX forward 10m–60m base per ticket; USD swap 25m–100m notional per ticket.
Trade-price slippage tolerance: large-cap equity 2.5–8 bp; mid/small-cap equity 12–30 bp; index future 0.4–1.5 bp of notional (0.2–0.8 tick); option 0.25–0.90 vol points, i.e. 140–500 bp of premium; FX forward 0.6–2.5 bp of base notional (0.7–2.7 pips on EURUSD); swap 0.20–0.90 bp of notional, i.e. 0.15–0.60 bp of running spread. Scale all slippage tolerances by 1.5–2.0× on 27 Nov and by 2.0–3.0× on 26 Nov.

8. REALISM NOTE

The equity band is stress-tilted rather than typical: 22–46% annual vol sits above the ~25% median for developed-market single stocks, which is intentional so that ordinary daily moves can breach tolerances without requiring an implausible shock. Beta 0.70–1.60 spans defensively-positioned health care through high-beta semis, so index-hedge ratios actually differ across lines. The index at ~5,000 with 13–16% vol and a 1.8% dividend yield is internally consistent, and the futures basis is the check that matters: Dec +6.6 pt and Mar +28 pt imply roughly 2.0–2.2% annualised, which is exactly the 3.6–3.8% short rate minus the 1.7–1.9% index yield, so a basis break outside ±3 pt is a real error rather than carry noise. The option is priced off the same numbers: a 5,050 call on a 5,003 forward with 24 days to expiry at 18% vol is worth about 72 points, so a 68–76 point baseline and 0.15–0.25 IV range are mutually consistent rather than independently invented. FX levels are one-year extensions of the 2024–25 envelope (EURUSD 1.09–1.15, GBPUSD 1.30–1.34, AUDUSD 0.64–0.67) and forward-point signs follow the rate differentials, which is what lets a mis-signed forward be detected as a break. The swap curve at 3.30/3.48/3.86 is mildly upward-sloping and above the expected 2026 policy path, and front-end vol exceeding long-end vol is the normal post-2022 regime. Two deliberate unrealisms, both load-bearing: the dividend's ex-to-pay gap is compressed to four days instead of the real two-to-four weeks, and the split and dividend settle inside the same seven-session window. The 27 Nov half-day and 26 Nov holiday are the main sources of false positives — stale marks and thin prints on those dates should be quarantined before anything is escalated as a break.
