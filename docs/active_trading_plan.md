# Active / automated trading: verification status and plan

**Prepared:** 2026-10-29. **Status:** research only; no live trading code exists. Live mode stays blocked until
the gates in section 1 are closed with evidence you hold, and you give an explicit activation instruction.

## 1. Webull Canada: what is verified

The answers you pasted read like an AI search summary. They carry search links and news citations, not a reply
from Webull support, and several claims did not match their cited sources:

| Claim | What the cited / primary source actually says | Status |
|---|---|---|
| Canadian accounts can connect AI assistants (MCP) | Webull Canada release, 2026-10-27: Canadians can connect accounts (Cash, Margin, TFSA, RRSP) to ChatGPT, Claude, Perplexity, Grok via MCP; rollout "by beginning of November" ([Yahoo/CNW](https://ca.finance.yahoo.com/news/webull-canada-introduces-ai-powered-130000216.html)) | **Verified** (press release) |
| AI/MCP can execute orders | Same release: "nothing is executed until the investor reviews and confirms the details on Webull" | **Contradicted** for MCP: human confirmation required |
| OpenAPI sandbox (paper) | developer.webull.com (read 2026-11-04): test environment `api.sandbox.webull.com`, region `us`, US stocks/ETFs; sandbox apps approved automatically; Canada not listed in the SDK README | **Verified for US**; Canada unconfirmed. Adapter built: `broker/webull.py` |
| Client agreement permits your own bot | Release disclaimer: Webull "assumes no liability for losses or errors arising from automated, client-scripted, or agent-generated orders" | **Implied, not explicit.** Read the client agreement |
| OpenAPI available to Webull Canada clients | Developer docs name no country ([docs](https://developer.webull.com/apis/docs/authentication/IndividualApplicationAPI/)); SnapTrade says Webull Canada exposes a developer API with "Read/Trade" via OAuth plus trade PIN ([SnapTrade](https://snaptrade.com/brokerage-integrations/webull-ca-api)) | **Plausible, unconfirmed** |
| PDT / free-riding rules | The cited FAQ is the US entity's (SEC/FINRA rules, "Good Faith Violation") ([FAQ](https://www.webull.com/help/faq/10954-Day-Trading-Rules)) | **Not applicable as stated** to Webull Canada |
| $0 commissions on CA and US stocks/ETFs | [webull.ca/pricing](https://www.webull.ca/pricing): $0; "Regulatory fees and exchange fees may apply"; FX fee not listed there | **Verified**; FX fee to check |
| TSX/TSXV/CSE API order access | The cited June 2026 release covers US 24/5 trading only | **Unverified** |

**To close the gate (cheap, you can do it):**
1. Log into the Webull Canada *website* and confirm *Developer Tool → My Application* exists for your profile.
   Screenshot it.
2. Email support@webull.ca and ask for a written reply: is OpenAPI order placement by my own software permitted
   for a Webull Securities (Canada) non-registered **cash** account, on Canadian and US marketplaces? Which
   client-agreement section governs it, and what are the rate limits?
3. Save that reply and the agreement section. That becomes `broker_permission_evidence`.

## 2. Running it without your laptop

Cost matters most at your scale. A monthly cost C needs a monthly return of C ÷ capital just to break even:

| Monthly cost | Break-even return on $50 | on $2,000 |
|---|---|---|
| $1 | 2.0% / month | 0.05% |
| $5 (typical small VPS) | 10% / month | 0.25% |
| $30 (paid data or news feed) | 60% / month | 1.5% |

| Option | Cost | Fit | Notes |
|---|---|---|---|
| Scheduled job (e.g. GitHub Actions cron) | Free tier minutes (check your plan's current limits) | End-of-day or a few runs per day; **not** real-time | Secrets in the platform's secret store; schedules can run late |
| Oracle Cloud Always Free VM | $0 | Always-on | Reported cut to 2 ARM cores / 12 GB on 2026-06-15; idle VMs may be reclaimed ([InfoQ](https://infoq.com/news/2026/07/oracle-cloud-free-tier-limits/)) |
| Google Cloud e2-micro Always Free | $0 (US regions only, reportedly) | Always-on, small | Secondary sources; a billing account is needed ([summary](https://bestusavps.pages.dev/deals/google-cloud-free)) |
| Small paid VPS | ~US$4–6 / month | Always-on | Not justified below roughly $1,000–2,000 of agent capital |

Recommendation: start with a **free scheduled job** making end-of-day decisions in paper mode. Move to an
always-on free VM only if a tested strategy genuinely needs intraday reaction. Keep broker keys in the cloud
provider's secret manager, never in the repo, and give the research/LLM component no access to them.

## 3. Data options

| Data | Free source | Paid upgrade | Worth paying at $50? |
|---|---|---|---|
| Quotes (Level 1) | Webull app/API (terms of API data to confirm) | Level 2 depth (free promo per webull.ca) | No |
| Daily OHLCV history | Broker API / free EOD sources | Vendor APIs | No |
| Earnings dates and filings | Company IR pages, SEC EDGAR, SEDAR+ | Consensus estimates (needed for "surprise") | No |
| Fed / macro | federalreserve.gov (FOMC statements, calendar), FRED, Bank of Canada | n/a | Free is enough |
| News | Regulator/issuer RSS, press-release wires | News APIs ($$) | No |
| FX | Bank of Canada daily rates (also the tax-record source) | n/a | Free is enough |

## 4. Strategy evidence (honest summary)

- **Retail day trading mostly loses.** Among Brazilian individuals who persisted at day trading, about 97% lost
  money (Chague, De-Losso & Giovannetti, 2019). Taiwan data show under 1% were predictably profitable (Barber,
  Lee, Liu & Odean).
- **Published edges decay.** Returns of published predictors are about 58% lower after publication (McLean &
  Pontiff, 2016). Post-earnings-announcement drift has largely disappeared in recent US data outside microcaps
  (Martineau, 2021).
- **News/LLM signals:** studies report headline-sentiment effects, but they concentrate in small, costly-to-trade
  stocks and decay. Historical tests of LLMs are contaminated: the model may already "know" what happened next.
- **What is defensible at your scale:** treat events (earnings, FOMC days) primarily as **risk filters**, e.g. no
  new positions in a stock into its earnings release, smaller size on Fed days. Use low-frequency, rules-based
  signals that can be tested out of sample with costs. Any candidate must pass **paper trading against
  pre-registered criteria** (minimum months, max drawdown, after-cost result vs buy-and-hold) before real money.

## 5. Multi-agent consensus design (if built)

- Several LLM "reader" agents extract **structured facts with source URLs** from news, earnings releases and Fed
  statements: what happened, when it became public, the affected tickers, and a confidence level.
- A checker compares them. Disagreement or a missing source means **no signal**. Consensus among copies of the same
  model is not independent evidence, because their errors are correlated, so prefer agreement with primary
  sources over agreement between agents.
- The output is an input to the deterministic strategy and policy engine. **No LLM places, sizes or approves
  orders**, and none holds broker keys (`research.py` boundary, enforced by tests).
- Budget: $0 today, so this stays a design until a fixed monthly LLM budget is set. Don't tie the budget to
  profits: that ties spending to noise.

## 6. Staged plan

1. Close the Webull gate (section 1). ~~Open a **non-registered cash** account~~ done 2026-10-30 ($100 funded).
2. Paper-trade end-of-day rules with event risk filters, on a free scheduled job. Record results and run the
   tax-reserve report monthly.
3. Review the paper results against criteria set in advance. Get a tax professional's view (see the PDF).
4. Only then, with your explicit instruction: a Webull adapter (official SDK; read-only first), hard loss limits,
   kill switch, the owner-profile loss limits and the trade-plan gate (2:1 minimum, 1% risk per trade).

Status 2026-11-04: step 2 is built as the daily paper pipeline (`docs/paper_trading.md`). Open decisions
are in `status-quo.md`.
