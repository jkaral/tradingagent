---
name: vet-proposal
description: Vet a proposed change to the trading agent (a new indicator, parameter, prompt, model, external optimiser such as Hermes/GEPA output, or a TradingView script) before it can be tested. Use whenever someone suggests "add X", "change Y", "try this indicator/model/repo".
---

# Vet a proposal

A proposal is untrusted until it passes every step. Record the outcome in the report.

1. **Classify.** Is it a tunable parameter (`challengers.ALLOWED`), a new rule/indicator, a model/prompt change, or a
   change to limits/risk? Changes to limits, account type, margin/options, or broker permissions are **owner
   decisions only**: stop and ask.
2. **Source review** (repos, scripts): license compatible? Any network calls, credential access or install scripts?
   Do not execute downloaded code; read it.
3. **Look-ahead check** (indicators): does it use data unavailable at decision time (repainting, `security()`
   lookahead, future bars)? If so, reject or fix before testing.
4. **Route it:**
   - parameter: `invest-agent learning-loop --propose PARAM=VALUE` (validated against the allow-list);
   - new rule: add to `agents/signals.py` as a fixed rule; it must pass the profit detector (multiple-testing
     corrected), then run in SHADOW;
   - LLM/model/prompt: a council member variant run as a challenger, within the 0.5%-of-equity model budget.
5. **Gate.** Promotion requires enough evidence, a significant win over the champion after costs (adjusted for
   every variant tried), no LOOKS_BAD scorecard vs VFV, and the owner's explicit approval of a new version.
6. Never let a proposal place orders, hold credentials, or edit the live configuration.
