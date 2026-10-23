# Canadian tax considerations: memo for discussion with a tax professional

**Prepared:** 2026-10-23. **Not tax advice.** This memo organises sources and open questions so a
qualified Canadian tax professional can review your situation efficiently. It does not determine
how your activity will be taxed and does not estimate the likelihood of a CRA assessment.

Your stated objective is to avoid *unintentionally* operating an account as a trading business. That
calls for transparent, long-term investing with accurate records. It is not a matter of concealing
activity or avoiding reporting. Canada has no "day-trading account registration", and no source reviewed
gives a number of trades or a holding period that guarantees capital treatment.

## 1. Sources reviewed and their status

| Source | Status | Use here |
|---|---|---|
| Income Tax Act (ITA), Justice Laws site, "current to 2026-09-30": ss.146(4), 146.2(6)-(6.1), 146.3(3), 146.6(3)-(4), 47(1), 54 "superficial loss" | Current legislation | Legal rules |
| CRA Income Tax Folio **S3-F10-C1**, *Qualified Investments - RRSPs, RESPs, RRIFs, RDSPs, FHSAs and TFSAs*, ¶1.86-1.89 (effective 2024-05-28) | **Current** CRA guidance | Registered-plan business income |
| CRA Interpretation Bulletin **IT-479R**, *Transactions in Securities* | **ARCHIVED** ("will not be updating it"); still cited by the current folio (¶1.87) for court-developed factors | Factors only, flagged as archived |
| *Ahamed v. The King*, 2023 TCC 17; appeal dismissed as *Canadian Western Trust Co. v. The King*, 2024 FCA 108 | Case law (identified via secondary sources; the decision text itself was not retrieved) | A TFSA can carry on a business even when trading only qualified investments |
| Wealthsimple help: "Day trading at Wealthsimple" | Broker information, not law | Broker monitoring and restrictions |

## 2. What the sources support (legal requirements)

**Business vs. capital is a question of fact.** Folio S3-F10-C1 ¶1.87 says whether a taxpayer carries on a
business "is a question of fact" and points to the factors in IT-479R. IT-479R ¶11 lists (archived):
(a) frequency of transactions, or a quick turnover of properties; (b) short holding periods; (c) knowledge of
or experience in securities markets; (d) security transactions forming part of the taxpayer's ordinary
business; (e) substantial time spent studying markets and investigating purchases; (f) purchases financed
mainly on margin or other debt; (g) advertising or otherwise making known a willingness to buy securities;
(h) securities that are normally speculative or non-dividend paying. ¶12: no single factor is
determinative, but a combination may be. **Intention** at acquisition is also relevant in the case law.
These factors are qualitative. This project does not convert them into a score or probability.

**s.39(4) election (Canadian securities).** It deems Canadian securities to be capital property; it
"cannot be rescinded" (IT-479R ¶2) and is unavailable to, among others, traders or dealers in securities
and non-residents (s.39(5); IT-479R ¶3). Whether to make it is a decision for you and your advisor; this
software never makes elections.

## 3. Account-specific considerations

| Account | What the sources say | Practical implication |
|---|---|---|
| **TFSA** | s.146.2(6): the TFSA trust is not taxable *except* on income from carrying on a business (and from non-qualified investments). *Ahamed* / 2024 FCA 108: this applies even when the business is trading qualified investments. s.146.2(6.1): the **holder is jointly and severally liable** with the trust for tax attributable to the business; the issuer's liability is capped. Folio ¶1.86: the plan reports on a T3 return. | A trading pattern in a TFSA can turn "tax-free" growth into taxable business income for which you are personally liable. |
| **FHSA** | s.146.6(3)-(4): parallel structure. The trust is taxable on business income and the holder is jointly and severally liable. | Same concern as the TFSA. |
| **RRSP** | s.146(4)(b)(ii): business income is reduced by income "from, or from the disposition of, qualified investments". Folio ¶1.89 gives day trading of qualified investments as an example of income excluded from this tax. | Business-income risk for qualified-investment trading is much lower. Other registered-plan rules (qualified/prohibited investments, advantage rules, withdrawals) still apply. |
| **RRIF** | s.146.3(3)(c),(e)(ii): same qualified-investment carve-out as the RRSP. | As for the RRSP. Minimum withdrawals are a liquidity input to policy. |
| **Non-registered** | Gains are either on capital account (taxable capital gain at the inclusion rate) or on income account (fully taxable business income), depending on the facts. ACB of identical properties is **averaged** (s.47(1)), and superficial losses are denied (s.54) and added to the ACB of the substitute (s.53(1)(f)). | Accurate CAD records, pooled ACB, return of capital and superficial-loss tracking are required. See `tax.py`. |

Other account-specific items to raise with a professional, which this project has not verified:
foreign (e.g. US) withholding tax on dividends and how it differs between RRSP/RRIF and TFSA/FHSA; T1135
foreign-property reporting thresholds for non-registered holdings; contribution-room limits and
over-contribution penalties (TFSA/FHSA/RRSP); and Québec-specific rules if you live there.

The 2024 proposal to raise the capital gains inclusion rate was reported cancelled on 2025-03-21. This
comes from law-firm and news summaries; the Department of Finance release was not retrieved. Confirm the
rate that applies to you.

## 4. Broker restrictions (separate from tax)
Wealthsimple monitors activity and may block transactions it considers inappropriate, with "no set
threshold". It expects use "without the use of electronic aids (such as APIs, algorithms ...)". These are
**contractual and platform** constraints. Complying with them does not change the tax analysis, and the tax
analysis does not change them.

## 5. Your conservative investment-policy limits (your choices, not law)
Configured in `InvestmentPolicy`: monthly review with no requirement to trade, contribution-first buying,
rebalancing bands, an optional minimum holding period, rolling order-count and turnover limits, long-only
and no margin, limit orders only. These support a genuinely long-term approach and leave a clear record of
intent. **They are not safe harbours.** Staying within them does not guarantee capital treatment, and
exceeding them does not establish a business.

## 6. Unresolved: needs a Canadian tax professional
1. How your own facts (history, occupation, time spent, knowledge, financing, intention) bear on the
   capital vs. income characterisation, per account.
2. Whether any past activity in a TFSA/FHSA could be viewed as carrying on a business, and what to do about it.
3. Whether a s.39(4) election is appropriate. It is irreversible and has eligibility conditions.
4. Treatment of affiliated persons (e.g. a spouse) and of your own registered plans for superficial
   losses. Secondary sources report CRA's view that repurchases in your RRSP/TFSA can trigger the rule.
5. Correct FX rates and source for CAD conversion, and settlement-date vs trade-date conventions.
6. Treatment of specific distributions (return of capital, reinvested/phantom distributions, foreign
   income) using issuer T3/T5/NR4 slips.
7. Provincial considerations for your province of residence.

See `docs/accountant_checklist.md` for a one-page list to bring to that meeting.
