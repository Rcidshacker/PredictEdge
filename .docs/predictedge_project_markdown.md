# 04 PredictEdge

## Prediction market alpha screener using real-world macro signal divergence

**Categories:** Prediction Markets · Alternative Data · Macro Traders

WorldMonitor's CII scores and geopolitical feeds are cross-referenced against Polymarket contract prices in real time.
When the hard data says one thing and the market prices another, that's a signal.

---

## THE PROBLEM

Polymarket has $1B+ in trading volume on geopolitical contracts. Most traders price these from news headlines alone.

WorldMonitor already pulls and parses Polymarket contracts AND maintains hard geopolitical signals (CII, ACLED, military data).

Nobody has built a screener that surfaces divergence between prediction market odds and real-world intelligence data.

---

## THE PRODUCT

A screener dashboard showing all active Polymarket geopolitical contracts alongside WorldMonitor's composite signal for the same event/country.

### Divergence Score

```text
|Polymarket implied probability − WM signal probability|
```

Contracts are ranked by:
- divergence
- liquidity

Clicking a contract shows:
- full WM country brief
- CII delta
- ACLED event timeline
- BIS/FRED macro overlay

Users can set divergence threshold alerts.

AI (Groq) generates a "signal brief" explaining the specific discrepancy for each flagged contract.

---

## WORLDMONITOR USED

- Polymarket integration (4-tier fetch, volume-ranked, already implemented)
- CII scoring engine
- ACLED conflict events
- BIS + FRED macro indicators
- Groq/Ollama AI pipeline
- Prediction market tag-country matching

---

## TARGET USERS

- Prediction market power users
- Macro hedge fund researchers
- Geopolitical risk analysts

---

## MONETIZATION

- Free: 5 alerts/day
- Pro: $15/month
  - unlimited alerts
  - AI signal briefs
  - historical divergence data

---

## BUILD PROFILE

| Category | Details |
|---|---|
| Timeline | 2 months |
| Difficulty | Low–Medium |
| Novelty | Very High |
| Stack | TypeScript (WM finance variant fork) · Groq AI · WebSocket alerts · Supabase for alert persistence |

---

## RESUME SIGNAL

- Fastest to ship
- Novel alternative data product
- Prediction markets are hot in fintech
