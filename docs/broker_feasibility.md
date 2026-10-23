# Wealthsimple integration feasibility

**Checked:** 2026-10-23. Re-check before any change in operating mode; these pages change often.
**Conclusion:** No authorised way for third-party software to trade through, or read from, a
Wealthsimple self-directed account was found. **Live order submission is disabled.** The system
runs in paper mode, or in manual-proposal mode where you enter every order yourself.

## Summary

| Capability | Technically possible? | Authorised for third-party software? | Status in this project |
|---|---|---|---|
| Authentication | No public API or OAuth programme found | No | **Blocked**. No login automation, cookie extraction or MFA handling |
| Read balances / positions | Only by manual export (holdings report CSV) | Export by the account holder only | **Manual**. User-provided CSV import |
| Read transaction history | Manual export (activity statement CSV/PDF, monthly statement CSV) | Export by the account holder only | **Manual**. User-provided CSV import |
| Read orders and fills | Only through the exports above | No | **Manual**. Fills are recorded with `record-fill` |
| Submit / cancel orders | No documented interface | No; see "electronic aids" below | **Blocked**. Proposals are entered by hand |
| Your account type | Unknown (no answer yet) | n/a | Paper portfolio is **hypothetical** |

An unofficial library, a working private endpoint or a third-party claim would **not** count as
evidence of authorisation. None was used and none will be added (`broker/wealthsimple.py` is a
labelled stub whose every method raises).

## Evidence

### 1. Help article: "Day trading at Wealthsimple"
<https://help.wealthsimple.com/hc/en-ca/articles/360056581214-Day-trading-at-Wealthsimple>
(article metadata: edited 2026-04-30, updated 2026-10-22). The HTML page returned HTTP 403 to automated
fetches, so the text was read from the same help centre's public article JSON endpoint. Key statements:

- "Day trading is not generally encouraged in our trading accounts."
- "There can be tax implications associated with day trading in all account types, including RRSPs and
  TFSAs. If you're considering day trading, we recommend speaking with a tax specialist..."
- "As a member firm of the Canadian Investment Regulatory Organization (CIRO), Wealthsimple reserves the
  right to monitor trading activity and block transactions at our discretion if the trading activity is
  determined to be inappropriate. There is no set threshold or a number of trades that would be considered
  'inappropriate'. The expectation is that you're using the platform for its intended use which is
  investing in stocks and ETFs **without the use of electronic aids (such as APIs, algorithms, and more)**."

This is the decisive statement against third-party automated trading.

### 2. Terms of use
<https://www.wealthsimple.com/en-ca/legal/terms>. The page states the new Terms apply to new clients
immediately and to existing clients from **2026-09-27**. Relevant provisions, as summarised from the page:

- §3 Security: credentials "must not" be shared or disclosed. This rules out handing credentials to software.
- §7 Restrictions: no "copy, scrape, crawl, or data-mine the Platform"; no "frame, mirror, or otherwise
  incorporate the Platform ... into another ... application, or service"; no "reverse engineer,
  decompile, or disassemble the Platform"; no harmful "scripts, agents, or programs".
- §6: access may be suspended or terminated for a breach.
- No clause grants API access.

### 3. Automated Investing disclosure
<https://www.wealthsimple.com/en-ca/legal/automated-investing-disclosure>. It describes **Wealthsimple's
own** order-execution-only automation, which executes trades "mechanically in accordance with your
authorizations, standing instructions" (deposits, withdrawals, client-initiated rebalances, corporate
actions). It notes "We do not monitor or rebalance your account for drift." It does **not** authorise
third-party trading software. A Wealthsimple-native automation feature does not make outside automation permissible.

### 4. Data exports (manual)
- "Request a custom statement" (<https://help.wealthsimple.com/hc/en-ca/articles/35654428540571>): holdings
  reports (CSV), realized gain/loss reports (CSV), custom activity statements (CSV or PDF), on web only.
- "Find your monthly statements" (<https://help.wealthsimple.com/hc/en-ca/articles/360056580894>):
  monthly statements in PDF and CSV, bulk download.
- "Understand the transaction codes on your monthly statements"
  (<https://help.wealthsimple.com/hc/en-ca/articles/57272068766619>): codes such as BUY, SELL, DIV, ROC,
  NCDIS, STKDIS, STKREORG, FXCONVERSION, NRT, CONT.

The **exact CSV column headers have not been verified**, because no real export was available. The
importer uses an explicit column mapping that you confirm against your own file.

### 5. Open banking
"What is open banking?" (<https://help.wealthsimple.com/hc/en-ca/articles/40878485117979>) says Canada's
framework is "not yet available". Revisit when consumer-driven banking launches; it may eventually
provide an authorised **read** path. Nothing indicates it would authorise order submission.

### 6. Order mechanics relevant to proposals
- Limit orders for stocks and ETFs expire at market close by default and are "any-part orders" (partial
  fills are possible). Limits far from market are auto-cancelled
  (<https://help.wealthsimple.com/hc/en-ca/articles/4413542412187>).
- Fractional orders are market orders only, with a $1 minimum
  (<https://help.wealthsimple.com/hc/en-ca/articles/4413542937627>). The default policy here allows only
  limit orders, so proposals use whole shares unless you change both the instrument metadata and the policy.
- A currency conversion fee applies to USD trades for clients who are not USD-account subscribers (day-trading
  article). The fee *rate* is not encoded as fact: `costs.fx_cost_bps` is a labelled assumption to verify.

## Decisions
1. `OperationalMode.LIVE` is unreachable. `ExecutionService` requires `SUBMIT_ORDER == SUPPORTED_AUTHORIZED`,
   documented permission evidence, a complete non-hypothetical policy, and passing live-activation checks.
2. Manual-proposal mode produces tickets for you to review and enter yourself. Manual entry addresses
   the broker's "electronic aids" expectation for order placement. It does **not** resolve tax questions:
   CRA looks at the pattern of activity, not at how orders were keyed in.
3. Nothing in this project switches brokers, opens accounts, moves money or subscribes to paid services.

## Alternative brokers (researched 2026-10-23; information, not a recommendation)
Checked because the account holder asked whether another broker would make automation easier.

| Broker | Automated order entry for an individual's own software? | Source |
|---|---|---|
| Robinhood (Canada) | **No stocks, ETFs or TFSA in Canada**; the Canadian offering is crypto only | [Broker Guide Canada](https://www.brokerguide.ca/blog/is-robinhood-available-in-canada), [Lodavo](https://www.lodavo.ca/blog/robinhood-alternatives-canada) (secondary sources) |
| Questrade | Personal API apps are **read-only** (account and market data). Placing orders is limited to approved *partner* developers, and the end-user agreement restricts automated orders except where Questrade allows them | [Questrade API getting started](https://www.questrade.com/api/documentation/getting-started), [API access agreement](https://www.questrade.com/disclosure/legal-notice-and-disclosures/api-access-agreement) |
| Interactive Brokers Canada | IBKR's own docs: IB Canada does **not** allow users' own applications to submit orders through the API for **products traded on a Canadian exchange or marketplace**. US-listed products in a Canadian TFSA were not confirmed | [TWS API limitations](https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/tws-api-limitations) |

Implications: no option found permits an individual's own software to place orders for **Canadian-listed**
securities. That covers TSX-listed CDRs and ETFs such as those in the current TFSA. A Questrade personal API
could provide an authorised **read-only** data path (positions, balances, executions) without scraping.
Switching brokers changes none of the tax analysis. If a TFSA is ever moved, it must be a direct
institution-to-institution transfer: a withdrawal re-adds contribution room only on the following
1 January, so withdrawing and re-depositing in the same year can create an over-contribution.
This project will not open accounts, transfer funds or switch brokers without explicit instruction.

## What would change this
Only written, current authorisation from Wealthsimple (an official API programme or partner agreement
covering your account type), recorded in `AccountProfile.broker_permission_evidence`, followed by an
explicit activation instruction from you. Even then, the stage-6 checklist in `docs/runbook.md` applies.
