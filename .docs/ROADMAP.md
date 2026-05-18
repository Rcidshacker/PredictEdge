# PredictEdge — Product Roadmap

> Prediction market alpha screener · divergence of Polymarket odds vs WorldMonitor hard signals
> Based on LLM Council analysis · April 2026

---

## Overview

| Phase | Name | Timeline | Gate |
|---|---|---|---|
| 0 | Backtest sprint | Weeks 1–2 | Gate 1 — signal validation |
| 1 | Core signal engine | Weeks 3–5 | Gate 2 — taxonomy completeness |
| 2 | MVP screener dashboard | Weeks 6–7 | Gate 3 — retention signal |
| 3 | Alerts, AI brief, Stripe | Weeks 8–9 | Gate 4 — AI quality bar |
| 4 | Institutional API tier | Month 3+ | Prerequisite: paid growth confirmed |

**Every gate is a hard stop.** Pass criteria must be documented before moving forward.
Fail on Gate 1 → pivot to MacroJournal (Product 01). Do not continue PredictEdge.

---

## Phase 0 — Backtest Sprint

**Timeline:** 2 weeks
**Output:** Pure Python. No UI. No product code.

### What you build
- Pull Polymarket historical contract resolution data (v2 API, back to 2020)
- Pull WorldMonitor historical CII scores + ACLED conflict events for matching countries
- Compute divergence score: `|Polymarket implied probability − WM signal probability|`
- Run classification model: does divergence predict contract resolution better than Polymarket odds alone?

### What you measure
| Metric | Target |
|---|---|
| AUC on holdout set | > 0.58 |
| Minimum resolved contracts in holdout | ≥ 40 |
| Baseline comparison | Naive Polymarket odds (AUC ≈ 0.50) |

### Expected output
- `backtest/results/gate1_report.md` containing: AUC score, precision/recall, sample size, plain-language interpretation, and explicit go/kill decision.

### Risks to watch
- Polymarket v2 API rate limits and authentication — de-risk in Week 1 before any analysis
- WM CII/ACLED historical data coverage may be sparse for niche contracts — document gaps
- High-volume contracts (US elections, major conflicts) may show weak divergence because Polymarket is already efficient on those — segment results by contract liquidity tier

---

## Gate 1 — Signal Validation

| | |
|---|---|
| **Pass criterion** | AUC > 0.58 on holdout set of ≥ 40 resolved contracts |
| **Pass action** | Proceed to Phase 1 |
| **Fail action** | Stop PredictEdge. Redirect full effort to MacroJournal (Product 01). Document the null result. |

> The entire product thesis rests on this gate. Do not skip it, soften it, or reframe the threshold post-hoc.

---

## Phase 1 — Core Signal Engine

**Timeline:** Weeks 3–5 (post Gate 1)
**Output:** Live REST endpoint returning ranked divergence scores. No user-facing UI yet.

### Three parallel workstreams

#### 1.1 Taxonomy mapping
Match natural-language Polymarket contracts to structured WM country/event tags.

- Build NLP classifier for coarse country + event type extraction
- Manually curate seed list of top-100 active contracts (non-negotiable baseline)
- Log `mapping_coverage` metric daily once engine is live
- **Warning:** This is the highest-risk engineering task in Phase 1. Do not treat it as a one-week side task.

| Milestone | Check |
|---|---|
| Top-100 seed list complete | Manual review sign-off |
| NLP classifier running | Precision ≥ 0.80 on seed set |
| Coverage metric logging | Dashboard or log output confirmed |

#### 1.2 Live divergence scoring
- Poll Polymarket active contracts on schedule
- Score each mapped contract against WM CII/ACLED/BIS/FRED signals
- Cache results in Redis (existing WM caching layer)
- Expose `GET /divergence` → ranked contract list with scores

#### 1.3 Latency audit
- Measure signal age from triggering news event to divergence record update
- Log `signal_age_hours` on every divergence record
- Establish freshness SLA before Phase 2 ships

| Metric | Target |
|---|---|
| Signal latency after news event | < 4 hours |
| Coverage of top-100 contracts | ≥ 80% |

### Risks to watch
- Polymarket API changes mid-phase: log in `engine/polymarket/API_INCIDENTS.md`, evaluate Kalshi as fallback
- If coverage drops below 70% at any point, treat as P1 incident
- WM data update cadence may be slower than Polymarket re-pricing — measure this explicitly

---

## Gate 2 — Taxonomy Completeness

| | |
|---|---|
| **Pass criterion** | ≥ 80% of top-100 active Polymarket contracts mapped · signal latency < 4 hours measured and documented |
| **Pass action** | Proceed to Phase 2 |
| **Fail action** | Extend Phase 1. Do not ship a dashboard on top of broken taxonomy. |

---

## Phase 2 — MVP Screener Dashboard

**Timeline:** Weeks 6–7
**Output:** First user-facing release. Deployed and accessible to real users.

### What ships
- Contract list ranked by divergence score
- Per-contract WM country brief panel (CII, ACLED timeline, BIS/FRED overlay)
- "Last updated" timestamp on every signal — non-negotiable, a stale signal shown as live is a trust-destroying bug
- Basic onboarding

### What does NOT ship in Phase 2
- Alerts
- AI brief (Groq)
- Paywall / Stripe
- Institutional API
- Historical divergence data

### The one metric that matters
**D7 retention > 20% across first 20 real users.**
If users don't return after a week, the core action loop is broken — they see the divergence, find it interesting, and have nowhere to go. Fix the loop before adding features.

### Secondary signal
Users navigate into contract detail (not just scan the landing list). If nobody clicks through, the screener list is a dead end.

### Risks to watch
- Signal freshness UX: always show timestamp, never hide data age
- Single primary user framing: copy and UI should speak to geopolitical risk analysts, not traders

---

## Gate 3 — Retention Signal

| | |
|---|---|
| **Pass criterion** | D7 retention > 20% · users navigating into contract detail confirmed |
| **Pass action** | Proceed to Phase 3 |
| **Fail action** | Fix the action loop. Investigate whether the UX problem is: (a) no clear "what do I do with this?", (b) signal not compelling enough, or (c) wrong user. Do not add features on top of a broken loop. |

---

## Phase 3 — Alerts, AI Brief, Stripe

**Timeline:** Weeks 8–9
**Output:** First revenue. Freemium paywall live.

### What ships

#### Alerts
- Email + webhook alerts when divergence exceeds user-set threshold
- Free tier: 5 alerts/day
- Pro tier: unlimited alerts, $15/mo
- Supabase for alert persistence

#### Stripe paywall
- Free tier gated at 5 alerts/day and limited contract view
- Pro at $15/mo: unlimited alerts + AI signal briefs + historical divergence data
- Stripe Checkout integration

#### AI brief (Groq) — gated separately
- Plain-language explanation of the specific divergence for each flagged contract
- **Must pass Gate 4 eval before shipping**
- If briefs fail eval, ship Phase 3 WITHOUT the AI layer — alerts and Stripe are independent and do not wait

### Risks to watch
- AI brief hallucinations on specific contract details are a trust-destroying bug: disable immediately and log in `alerts/AI_BRIEF_INCIDENTS.md`
- $15/mo tier targets a thin user segment (sophisticated enough to want the signal, not sophisticated enough to build it) — watch conversion rate carefully
- Do not expect meaningful revenue in Week 1; goal is validating willingness to pay

---

## Gate 4 — AI Quality Bar

| | |
|---|---|
| **Pass criterion** | 5-person eval rates Groq briefs ≥ 4/5 for accuracy and usefulness. Eval must include domain experts, not just the dev team. |
| **Pass action** | Ship AI brief layer |
| **Fail action** | Ship Phase 3 without AI brief. Iterate on prompt + model. Re-eval before next attempt. |

> A bad AI explanation is worse than no explanation. It undermines the divergence signal itself.

---

## Phase 4 — Institutional API Tier

**Timeline:** Month 3+
**Prerequisite:** > 10 paying users from Phase 3 organic growth. Do not plan engineering resources before this is confirmed.

### What this phase is
- REST API at $299/mo with SLA
- Kalshi integration (multi-platform, US-regulated)
- Historical divergence data export
- Webhook-based alert delivery for procurement/risk systems

### What this phase is NOT
- A pivot away from the screener — the dashboard stays the primary product
- A reason to build enterprise sales infrastructure before the product is proven

### Why Kalshi matters here
Kalshi is US-regulated and growing. Polymarket's US legal status remains uncertain. By Phase 4, a multi-platform approach (Polymarket + Kalshi) reduces single-source dependency and broadens the contract universe.

---

## Regulatory Boundary

PredictEdge is an analytics and research product. It is not a trading platform.

**Never:**
- Accept or transmit money for prediction market positions
- Provide direct buy/sell recommendations on specific contracts
- Store user trading activity or position data

**Always:**
- Frame outputs as research signals, not trading advice
- Show data age and source on every signal
- Keep the product on the right side of the screener/advisor line

---

## Decision Log

| Date | Decision | Rationale |
|---|---|---|
| April 2026 | Primary user = geopolitical risk analyst | Council identified three conflated audiences; single user chosen for clear product voice |
| April 2026 | $15/mo tier retained for Phase 3, reviewed post-launch | Council flagged thin middle-tier user; retained but conversion rate will inform Phase 4 pricing |
| April 2026 | AI brief gated independently from alerts/Stripe | Bad AI output destroys signal trust; gates decoupled so revenue doesn't wait on AI quality |
| April 2026 | Kalshi deferred to Phase 4 | Reduces Phase 1–3 scope; Polymarket sufficient for validation |
| April 2026 | Fail on Gate 1 → pivot to MacroJournal | Council: thesis is unvalidated; MacroJournal has no equivalent empirical dependency |

---

*Last updated: April 2026 · PredictEdge internal*
