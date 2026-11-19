# Order ticket for the session after 2026-11-18

- Status: **ENTER**
- Book: `lab` (paper; no proven edge)
- Account: Webull PAPER account (only if your Claude connector shows it)
- Ticket hash: `c0248ce8774d` · data `3ce2629e18aa`

| # | Symbol | Exchange | Side | Quantity | Type | Limit | Currency | Time in force |
|---:|---|---|---|---:|---|---:|---|---|
| 1 | XIU | TSX | BUY | 31 | LIMIT | 52.36 | CAD | DAY |

Expected positions after these orders fill: XIU (TSX) 31

## Paste this into your Claude conversation that has the Webull connector

```
Enter pre-approved paper-trading ticket c0248ce8774d. Rules: stage ONLY the orders below, exactly as written
(symbol, exchange, side, quantity, LIMIT price, DAY). Do not add, remove, resize or change any order, and
give no trading opinions. Use this account only: Webull PAPER account (only if your Claude connector shows it). If that account is not available,
stop and tell me. First read my positions in that account and list any differences from the expected
positions, but do not act on them. Then stage each order for my confirmation in the Webull app.
1. BUY 31 XIU (TSX) LIMIT 52.36 CAD DAY
Expected positions after fills: XIU (TSX) 31
```

Before you confirm each order in the app, check the symbol, side, quantity, limit and account against this table.
