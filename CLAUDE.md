# CLAUDE.md — PredictEdge

Behavioral guidelines for AI-assisted development on PredictEdge.
Inherits the Karpathy coding discipline baseline and extends it with
project-specific context, stack rules, phase gates, and known risk areas.

**Tradeoff:** These guidelines bias toward caution over speed.
For trivial tasks, use judgment.

---

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

PredictEdge-specific: the divergence signal hypothesis is **unvalidated**.
Never write product code that assumes the signal works until Gate 1
(backtest AUC > 0.58) has been passed. If asked to build screener UI
before Gate 1, push back.

---

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

Phase-scoped: only build what the current phase requires.
Do not pre-build Phase 3 alert infrastructure while in Phase 1.
Do not add institutional API endpoints while in Phase 2.

---

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: every changed line should trace directly to the user's request.

---

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add divergence scoring" → "Write tests for known Polymarket/WM pairs, then make them pass"
- "Fix the taxonomy mapper" → "Write a test that reproduces the mismatch, then fix it"
- "Add alert trigger" → "Write test for threshold breach, then make it pass"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently.
Weak criteria ("make it work") require constant clarification.

---

## 5. Project Context

### What PredictEdge is

A prediction market alpha screener. It surfaces divergence between
Polymarket contract odds (crowd-priced) and WorldMonitor's hard
geopolitical signals (CII scores, ACLED conflict data, BIS/FRED macro).

Core thesis: when quantified hard data and crowd odds diverge, that
divergence is informative. This thesis is **unvalidated** until the
Phase 0 backtest passes Gate 1.

### Primary user (single, chosen)

Geopolitical risk analyst who uses Polymarket as a calibration tool —
not a retail trader. Designs and copy should speak to analysts, not
to "prediction market power users" or "macro hedge fund researchers."
One user, one voice.

### Repo structure (expected)

```
predictedge/
├── CLAUDE.md                  ← this file
├── backtest/                  ← Phase 0 only, pure Python
│   ├── fetch_polymarket.py
│   ├── fetch_wm_signals.py
│   └── divergence_backtest.py
├── engine/                    ← Phase 1 signal engine (FastAPI + Redis)
│   ├── taxonomy/              ← contract → country tag mapping
│   ├── divergence/            ← live scoring
│   └── latency_audit/        ← freshness SLA measurement
├── dashboard/                 ← Phase 2 screener UI (TypeScript)
│   └── src/
├── alerts/                    ← Phase 3 only, do not touch in Phase 1–2
├── api/                       ← Phase 4 institutional tier, do not touch earlier
└── tests/
```

---

## 6. Stack

| Layer | Technology | Notes |
|---|---|---|
| Signal engine | FastAPI (Python) | Thin routes only. Business logic in `engine/` modules. |
| Caching | Redis | Already wired in WorldMonitor. Use existing patterns. |
| Database | Supabase (Postgres) | Alert persistence (Phase 3+). Don't add tables before needed. |
| Frontend | TypeScript + React | Phase 2 dashboard. No framework sprawl. |
| AI briefs | Groq (`llama-3.3-70b`) | Phase 3+. Quality-gated before ship. Do not use for Phase 1–2. |
| Prediction market data | Polymarket v2 API | Rate limits apply. De-risk in Phase 0 Week 1. |
| Geopolitical signals | WorldMonitor (WM fork) | CII, ACLED, BIS/FRED, supply chain scores. |
| Payments | Stripe | Phase 3 only. |

**Do not add new dependencies without flagging them.**
Justify every new package against: does this already exist in WM's stack?

---

## 7. Phase Gates

These are hard stops. Do not skip or merge phases.

### Phase 0 — Backtest sprint (2 weeks)
**Goal:** Validate the divergence signal hypothesis.
**Pass criterion (Gate 1):** AUC > 0.58 on a holdout set of ≥40 resolved
Polymarket contracts, using WM CII/ACLED as predictor.
**Fail action:** Stop PredictEdge. Redirect to MacroJournal (Product 01).
**Output:** `backtest/results/gate1_report.md` with AUC, precision/recall,
sample size, and a plain-language interpretation.

### Phase 1 — Core signal engine (weeks 1–3 post-gate)
**Goal:** Live divergence scoring running against real Polymarket contracts.
**Pass criterion (Gate 2):**
- ≥80% of top-100 active Polymarket contracts successfully mapped to WM tags.
- Signal latency < 4 hours after a triggering news event.
**Output:** REST endpoint `GET /divergence` returning ranked contract list.

### Phase 2 — MVP screener dashboard (weeks 4–5)
**Goal:** First user-facing release. Screener list + WM country brief panel.
No alerts, no AI brief, no paywall yet.
**Pass criterion (Gate 3):**
- D7 retention > 20% across first 20 real users.
- Users navigate into contract detail (not just the landing list).
**Output:** Deployed dashboard. Retention tracked in Supabase.

### Phase 3 — Alerts, AI brief, Stripe (weeks 6–7)
**Goal:** First revenue. Freemium paywall live.
**Pass criterion (Gate 4 — AI quality bar):**
- 5-person eval rates Groq briefs ≥ 4/5 for accuracy and usefulness.
- If briefs score < 4/5, ship Phase 3 WITHOUT the AI brief. Do not hold up
  alerts and Stripe for AI quality. They are independent.
**Output:** Stripe subscription active. Alert system live. AI brief optional.

### Phase 4 — Institutional API (month 3+)
**Prerequisite:** Phase 3 shows organic paid growth (>10 paying users).
**Do not plan engineering resources for Phase 4 until this is confirmed.**

---

## 8. Known Risk Areas

These were surfaced by pre-build analysis. Flag immediately if any become
relevant during implementation.

### Polymarket API stability
Polymarket has changed data access policies multiple times. US regulatory
status is uncertain. If the v2 API changes or access is restricted:
- Log the incident in `engine/polymarket/API_INCIDENTS.md`.
- Evaluate Kalshi as fallback (US-regulated, growing, cleaner legal status).
- Do not silently work around API changes by scraping HTML.

### Taxonomy mapping complexity
Matching natural-language Polymarket contracts to structured WM country/
event tags is the highest-risk engineering task in Phase 1. It is NOT a
one-week side task. Budget for:
- An NLP classifier for coarse country/event extraction.
- A manual seed list of the top-100 contracts (non-negotiable baseline).
- A `mapping_coverage` metric logged daily once engine is live.

If coverage drops below 70% at any point, treat it as a P1 incident.

### Signal decay (data freshness)
Divergence signals decay within hours of news events as Polymarket re-prices.
If WM data updates slower than the event cycle:
- Measure and log `signal_age_hours` on every divergence record.
- Surface this in the dashboard UI — never show stale signals without a
  "last updated" timestamp visible to the user.
- A stale signal presented as live is a trust-destroying bug.

### AI brief quality
Groq-generated signal explanations that are generic or wrong actively
undermine trust in the divergence score itself. Rules:
- Never ship AI briefs without Gate 4 eval passing.
- The eval must include domain experts, not just the dev team.
- If briefs hallucinate specific contract details, disable the AI layer
  immediately and log in `alerts/AI_BRIEF_INCIDENTS.md`.

### Regulatory exposure
PredictEdge is an analytics product, not a trading platform. Never:
- Accept or transmit money for prediction market positions.
- Provide direct "buy/sell" recommendations on specific contracts.
- Store user trading activity or position data.
Keep it a screener and research tool. When in doubt, consult the
legal framing before shipping any new user-facing copy.

---

## 9. Testing Conventions

- Every signal engine module must have a corresponding test in `tests/`.
- Tests use `pytest`. No other test framework without explicit decision.
- Backtest code (Phase 0) does not need unit tests — it is exploratory.
  Production engine code (Phase 1+) does.
- Test naming: `test_<module>_<scenario>_<expected_outcome>`.
  Example: `test_divergence_scorer_high_cii_returns_high_score`.
- CI must pass before any merge to `main`.

---

## 10. What "Done" Means Per Phase

| Phase | Done means |
|---|---|
| Phase 0 | `gate1_report.md` exists, AUC documented, go/kill decision recorded. |
| Phase 1 | `/divergence` endpoint live, 80%+ coverage confirmed, latency < 4h measured. |
| Phase 2 | Dashboard deployed, D7 retention tracked, Gate 3 pass/fail recorded. |
| Phase 3 | Stripe live, alerts live, Gate 4 eval result documented. |
| Phase 4 | Only scoped after Phase 3 paid growth confirmed. |

"Done" is never "it works on my machine." Done means the gate criterion
is met and documented.

---

**These guidelines are working if:** gate criteria are treated as real
stops (not suggestions), the taxonomy mapper gets scoped correctly from
the start, no AI brief ships without eval, and every phase output is
documented before moving forward.
