# Order ticket for the session after 2026-11-05

- Status: **ENTER**
- Book: `lab` (paper; no proven edge)
- Account: Webull PAPER account (only if your Claude connector shows it)
- Ticket hash: `4ca2f8b0317e` · data `02e2e2724cd4`

| # | Symbol | Exchange | Side | Quantity | Type | Limit | Currency | Time in force |
|---:|---|---|---|---:|---|---:|---|---|
| 1 | VFV | TSX | BUY | 3 | LIMIT | 183.16 | CAD | DAY |
| 2 | XEQT | TSX | BUY | 14 | LIMIT | 44.05 | CAD | DAY |

Expected positions after these orders fill: VFV (TSX) 3, XEQT (TSX) 14

## Paste this into your Claude conversation that has the Webull connector

```
Enter pre-approved paper-trading ticket 4ca2f8b0317e. Rules: stage ONLY the orders below, exactly as written
(symbol, exchange, side, quantity, LIMIT price, DAY). Do not add, remove, resize or change any order, and
give no trading opinions. Use this account only: Webull PAPER account (only if your Claude connector shows it). If that account is not available,
stop and tell me. First read my positions in that account and list any differences from the expected
positions, but do not act on them. Then stage each order for my confirmation in the Webull app.
1. BUY 3 VFV (TSX) LIMIT 183.16 CAD DAY
2. BUY 14 XEQT (TSX) LIMIT 44.05 CAD DAY
Expected positions after fills: VFV (TSX) 3, XEQT (TSX) 14
```

Before you confirm each order in the app, check the symbol, side, quantity, limit and account against this table.
