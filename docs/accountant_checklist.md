# Accountant review checklist

Bring these to a Canadian tax professional. Accurate records support a review. They do **not**
establish a guaranteed tax outcome.

## Facts to provide
- [ ] Province of residence and tax residency status for each year in question.
- [ ] Every account you hold (TFSA, FHSA, RRSP, RRIF, non-registered, at any institution), plus accounts of
      a spouse/common-law partner or other affiliated persons that trade the same securities.
- [ ] Your occupation, and whether it involves securities, finance or trading.
- [ ] Approximate time spent on investing each month; any courses, subscriptions or tools used.
- [ ] Whether you have ever used margin, loans or a line of credit to invest.
- [ ] Written investment policy (export `InvestmentPolicy` with its version and approval date).

## Records this tool can produce (estimates; verify against broker slips)
- [ ] `invest-agent activity-report` per account and year: trade counts, trades by month, holding-period
      distribution of units sold, turnover, sells with nearby repurchases, borrowing (none), policy exceptions.
- [ ] `invest-agent tax-report` for non-registered accounts: pooled ACB by identical property, CAD
      proceeds/costs/outlays, return-of-capital adjustments, negative-ACB flags and potential superficial
      losses, with an explicit INCOMPLETE flag if any account or affiliated person is missing.
- [ ] Audit log export and review reports showing the reason recorded for each trade.

## Questions to ask
- [ ] Given my facts, is any account at risk of being treated as carrying on a business? Which factors matter most?
- [ ] For my TFSA/FHSA, is any past activity a concern, given s.146.2(6)/(6.1) and *Ahamed* (2024 FCA 108)?
- [ ] Should I consider a s.39(4) election? What are the consequences, given it cannot be rescinded?
- [ ] Which FX rate source and date convention should I use for USD transactions?
- [ ] Are my superficial-loss flags correct, including repurchases in registered plans or by my spouse?
- [ ] How should return of capital, reinvested distributions and foreign withholding tax be reported?
- [ ] Do I have T1135 or other foreign-reporting obligations?
- [ ] Are my contribution records (TFSA/FHSA/RRSP) consistent with CRA's?

## Not to rely on
- [ ] Any rule of thumb such as "under N trades" or "held more than N days is safe". There is no such safe harbour.
- [ ] The tool's policy checks. They implement *your* portfolio rules, not CRA tests.
