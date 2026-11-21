# Order ticket for the session after 2026-11-20

- Status: **ENTER**
- Book: `lab` (paper; no proven edge)
- Account: Webull PAPER account (only if your Claude connector shows it)
- Ticket hash: `ea60ca61c2e9` · data `025418642cab`

| # | Symbol | Exchange | Side | Quantity | Type | Limit | Currency | Time in force |
|---:|---|---|---|---:|---|---:|---|---|
| 1 | VFV | TSX | BUY | 4 | LIMIT | 176.73 | CAD | DAY |
| 2 | XEQT | TSX | BUY | 19 | LIMIT | 42.07 | CAD | DAY |
| 3 | XIU | TSX | BUY | 16 | LIMIT | 50.44 | CAD | DAY |

Expected positions after these orders fill: VFV (TSX) 4, XEQT (TSX) 19, XIU (TSX) 16

## Paste this into your Claude conversation that has the Webull connector

```
Enter pre-approved paper-trading ticket ea60ca61c2e9. Rules: stage ONLY the orders below, exactly as written
(symbol, exchange, side, quantity, LIMIT price, DAY). Do not add, remove, resize or change any order, and
give no trading opinions. Use this account only: Webull PAPER account (only if your Claude connector shows it). If that account is not available,
stop and tell me. First read my positions in that account and list any differences from the expected
positions, but do not act on them. Then stage each order for my confirmation in the Webull app.
1. BUY 4 VFV (TSX) LIMIT 176.73 CAD DAY
2. BUY 19 XEQT (TSX) LIMIT 42.07 CAD DAY
3. BUY 16 XIU (TSX) LIMIT 50.44 CAD DAY
Expected positions after fills: VFV (TSX) 4, XEQT (TSX) 19, XIU (TSX) 16
```

Before you confirm each order in the app, check the symbol, side, quantity, limit and account against this table.
