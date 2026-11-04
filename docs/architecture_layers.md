# Five-layer architecture: what exists, what to add, what to defer

This maps your proposed structure onto the code. "Defer" means it wouldn't pay for itself at the current scale
(tens to hundreds of dollars, $0 data and LLM budget), not that it's a bad idea.

## 1. Perception and data ingestion

| Component | Status | Notes |
|---|---|---|
| Streaming feeds (multimodal) | **Defer** | Decisions are end-of-day; streaming buys nothing until a strategy *proven* in shadow needs intraday data. Multimodal (charts, audio) adds cost with no tested benefit |
| State-space representation | **Exists** (simple) | `ResearchBrief`/`EvidencePacket`: a point-in-time feature vector per instrument (returns, volatility, staleness, events, edge stats). Every value is addressable by id, which is what the hallucination filter needs |
| Point-in-time data and event calendar | **Exists** | `PriceBook.latest/history(as_of)`, `EventCalendar.known_as_of`; tests prove no look-ahead |
| Knowledge graph | **Defer** | Useful for supply-chain or sector links across hundreds of names. With 3–5 instruments, a small table of facts per instrument is clearer and testable |

## 2. Cognitive and decision core

| Component | Status | Notes |
|---|---|---|
| Reasoning and planning | **Exists:** strategy builder → **council (bull, bear, neutral chair)** | The chair is the final decision-maker before risk. It weighs cited arguments; ties go to "do nothing" |
| Tool use | **Partly** | Agents call deterministic tools (edge test, tax estimate, sizing). LLM tool use waits for a budget |
| Short-term memory | **Exists** | The per-cycle brief and packets, plus the open-position record of the arguments behind each entry |
| Long-term memory (vector DB) | **Defer** | Retrieving "similar past situations" by embedding invites look-ahead and anecdote-driven decisions. Structured history (the audit log, edge reports, closed trades) already answers the questions that matter. Revisit when there are hundreds of closed trades |

## 3. Execution and action

| Component | Status | Notes |
|---|---|---|
| Deterministic execution engine | **Exists** | `execution.py`: outbox, idempotent client ids, reservations, lock, reconcile-before-retry, freeze on ambiguity |
| Asynchronous execution | **Not needed yet** | One account, end-of-day orders. The outbox already decouples intent from sending; async workers add failure modes (races) without benefit at this scale |
| Broker adapter | **Blocked** | Waiting on Webull Canada's written permission |

## 4. Risk guardrails and alignment

| Component | Status | Notes |
|---|---|---|
| Hard constraints | **Exists** | Non-registered only for active strategies, long-only cash, whole shares, position cap, orders per day, wash-trade guard, min price |
| Circuit breakers | **Exists** | Daily loss limit (smaller of $100 or 10% of start-of-day equity) and 10% monthly limit, both set 2026-10-30; drawdown pause, data-staleness and event blackouts. A pause stops new entries only; exits stay allowed |
| Kill switch | **Exists** | Blocks new submissions immediately; outstanding orders stay live until a cancel is confirmed |
| Hallucination filter | **Exists** | Council arguments must cite real evidence ids with matching values; LLM output must pass a strict schema and forbidden-key check, or it's dropped |
| Alignment boundary | **Exists** | No LLM or council member can create a buy, enlarge an order, approve itself, or see broker keys (enforced by tests) |

## 5. Evaluation, observability and feedback

| Component | Status | Notes |
|---|---|---|
| Continuous backtesting | **Exists** | Monthly walk-forward re-test of every rule through the profit detector |
| Shadow trading | **Exists** | Rules that fail run in SHADOW: recorded, never traded |
| Traceability and auditing | **Exists** | Agent message log (`.log.jsonl`), hash-chained audit log, versioned policy |
| Self-reflection | **Exists, safe version** | `reflection.py` links each closed trade to the arguments behind it and *suggests* weight changes only when the sample is large enough and the effect beats noise |

### Why reflection must not auto-adjust prompts or fine-tune models
- **Small samples:** a few dozen trades can't separate skill from luck. Adjusting to them is fitting noise; the
  system would "learn" whatever happened last month.
- **Silent drift:** a model that retrains on its own results can degrade without anyone noticing, and you lose
  the ability to say which version made which decision.
- **Look-ahead:** fine-tuning on outcomes, then backtesting the tuned model on the same period, makes results
  look better than they are.

So the loop is **measure → suggest → you approve a new parameter version → shadow test → only then live**.
Fine-tuning a model only makes sense with thousands of labelled, out-of-sample decisions and a budget. Neither
exists yet.

## Priorities that matter more than more layers
1. Written broker permission. (Province, loss limits and the account are set; see `config/owner-profile.toml`.)
2. Real point-in-time data and real event dates (issuer IR pages, federalreserve.gov) in place of synthetic data.
3. Three to six months of shadow and paper results judged against criteria fixed in advance.
4. Only then: LLM readers or LLM council members (a fixed budget), one at a time, each compared against the
   deterministic council it would replace.
