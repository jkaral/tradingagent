# Connecting the agent to Webull Canada through the Claude connector

Updated 2026-11-04. Webull Canada does not issue OpenAPI keys to its clients. The documented OpenAPI and
its sandbox cover Webull US accounts and US markets. What Webull Canada does offer (release of
2026-10-27) is a connector that links your account to AI assistants, including Claude, over MCP. In
Webull's words: "An AI assistant can help prepare an order, but nothing is executed until the investor
reviews and confirms the details on Webull." Webull also states that you are "solely responsible for all
trading decisions, order parameters prior to submission, prompt inputs, and the configuration and
behavior of any third-party tools or AI agents you connect."

So the link works like this, and it cannot run unattended:

```
 daily pipeline (deterministic, scheduled)      Claude + Webull connector              you, in the Webull app
 ─────────────────────────────────────────      ─────────────────────────              ──────────────────────
 decides, sizes, gates  ──► order ticket ──►     stages ONLY the ticket's orders  ──►   confirm or reject
 (var/paper/tickets/<date>.md, hashed)           reads positions, reports gaps          each order
```

The OpenAPI sandbox adapter (`broker/webull.py`) stays in the code, switched off
(`[webull] mirror_enabled = false`), in case Webull opens its API to Canadian accounts.

## The rules

1. **The pipeline decides; Claude transcribes.** The Claude conversation with the Webull connector stages
   only the orders in that day's ticket, exactly as written. It never adds, removes, resizes or re-prices
   an order, and never gives trading opinions. If anything doesn't match, nothing is entered.
2. **You confirm every order** in the Webull app after checking symbol, exchange, side, quantity, limit
   price, time in force and **account** against the ticket. If they don't match, reject the order.
3. **Paper first.** Until the graduation checklist in `status-quo.md` passes, enter tickets only into a
   Webull **paper** account, and only if the connector shows one. If it doesn't, don't enter tickets
   anywhere: the internal paper book is the record.
4. **Real accounts stay non-trading.** Set the real cash account to Non-Trading (read-only) or leave it
   unconnected. The TFSA is always Non-Trading, because active strategies are blocked there for tax reasons.
5. **Use Webull's own limits** where the connector offers them: order preview on, per-order value cap
   (no larger than the biggest ticket order), symbol allow-list equal to the universe in
   `config/paper.toml`, read-only on every other account.
6. **One clean conversation per ticket.** Use a dedicated Claude project or conversation for order entry,
   containing only the ticket. Don't browse the web, open news or paste outside text in it: content
   from those sources could try to steer an assistant that can stage orders.
7. **Only "ENTER" tickets.** A ticket marked DO NOT ENTER (a failed leakage or data check) is skipped.
   The ticket hash in your prompt must match the file.
8. **No stop or target orders yet.** The model handles exits in the next session's ticket. Resting
   protective stops at the broker are a must-have before real money (`status-quo.md`, item 4).
9. **Revoke access when idle.** Disconnect the connector in Claude's settings if you stop paper trading
   for a while.

## Next steps

1. **Connect, read-only first.** In Claude (claude.ai or the desktop app), open Settings → Connectors, add
   Webull and sign in with OAuth. Choose Non-Trading for every account at this stage. Accept the AI Tools
   Risk Disclosure only after reading it.
2. **Answer the paper-account question.** In that conversation, ask: "List my Webull accounts and their
   types. Is a paper trading account available through this connector?" Write down the answer.
   - **Paper account available:** set it to Trading and keep the real accounts Non-Trading. Put its name
     in `config/paper.toml` under `[tickets] account`.
   - **Not available:** leave every account Non-Trading. Use the connector only to read positions and
     history, and keep paper trading internal. Email support@webull.ca to ask whether paper accounts can
     be connected.
3. **Check whether this tool can see it.** Connectors added in claude.ai can also appear in Claude Code.
   Run `/mcp` here. If Webull is listed, Claude Code can read positions for reconciliation; staging
   orders still needs your confirmation in the app.
4. **Each trading evening** after the 18:45 run: open `var/paper/tickets/latest.md`. If it says ENTER and
   has orders, paste its instruction block into the order-entry conversation, compare each staged order
   with the table, and confirm in the app.
5. **Next build (after step 2):** a `fills record` command and a read-back step, so confirmed Webull fills
   land in the journal and the execution-gap learning runs.
