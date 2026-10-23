"""Research assistant boundary (outside the execution authority boundary).

* Model output is UNTRUSTED. It is parsed into a strict, closed schema;
  anything else is rejected.
* A research note can carry claims, evidence references and *suggestions*
  for the human to consider. It cannot carry orders, approvals, policy edits
  or credentials, and nothing in this module can reach the broker, approval
  or policy-registration code (enforced by an import-boundary test).
* Text sent to an external model is redacted and size-limited; spend is
  capped by a budget. A model outage or budget exhaustion only means "no
  research note" - deterministic checks keep running.
* No model client is bundled: ``ModelClient`` is a protocol you implement
  only after choosing a provider and budget.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .hashing import sha256_hex

MAX_INPUT_CHARS = 20_000
MAX_OUTPUT_CHARS = 20_000


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    statement: str = Field(max_length=1000)
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=10)
    uncertainty: Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"] = "UNKNOWN"
    limitations: str = Field(default="", max_length=1000)


class Suggestion(BaseModel):
    """A suggestion for the human. It has no effect unless the human edits and
    approves a NEW policy version through the normal process."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: Literal["WATCH", "DATA_QUALITY", "POLICY_QUESTION", "TAX_QUESTION_FOR_PROFESSIONAL"]
    text: str = Field(max_length=1000)


class ResearchNote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["research-note-1"] = "research-note-1"
    subject_instrument_ids: tuple[str, ...] = Field(default=(), max_length=20)
    summary: str = Field(max_length=2000)
    claims: tuple[Claim, ...] = Field(default=(), max_length=20)
    suggestions: tuple[Suggestion, ...] = Field(default=(), max_length=10)


FORBIDDEN_KEYS = re.compile(
    r"(approv|order|quantity|limit_price|side|policy|kill|credential|password|token|api[_-]?key|execute|submit)",
    re.IGNORECASE,
)


class ResearchRejected(ValueError):
    pass


def _walk_keys(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}.{k}", k
            yield from _walk_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_keys(v, f"{path}[{i}]")


def parse_model_output(raw: str, known_instruments: set[str]) -> ResearchNote:
    """Parse untrusted model output. Raises ResearchRejected on anything unexpected."""
    if len(raw) > MAX_OUTPUT_CHARS:
        raise ResearchRejected("output too large")
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ResearchRejected(f"not JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ResearchRejected("top-level value must be an object")
    for path, key in _walk_keys(data):
        if FORBIDDEN_KEYS.search(key):
            raise ResearchRejected(f"forbidden field {path}: research output cannot carry execution or policy data")
    try:
        note = ResearchNote.model_validate(data)
    except ValidationError as exc:
        raise ResearchRejected(f"schema violation: {exc.error_count()} error(s)") from exc
    unknown = set(note.subject_instrument_ids) - known_instruments
    if unknown:
        raise ResearchRejected(f"unknown instruments {sorted(unknown)}")
    return note


# ---------------------------------------------------------------------------
# Redaction and budget
# ---------------------------------------------------------------------------

_PATTERNS = [
    (re.compile(r"\b\d{3}[- ]?\d{3}[- ]?\d{3}\b"), "[REDACTED-9DIGIT]"),  # SIN-like / account-like numbers
    (re.compile(r"\b[A-Z0-9]{2,4}-?[0-9]{5,}\b"), "[REDACTED-ACCOUNT]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[REDACTED-EMAIL]"),
    (re.compile(r"\$?\b\d{1,3}(,\d{3})+(\.\d+)?\b"), "[REDACTED-AMOUNT]"),
]


def redact(text: str, extra_terms: tuple[str, ...] = ()) -> str:
    out = text
    for term in extra_terms:
        if term:
            out = out.replace(term, "[REDACTED]")
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out[:MAX_INPUT_CHARS]


@dataclass
class Budget:
    monthly_limit_cad: Decimal
    spent_cad: Decimal = Decimal("0")
    month: str = ""

    def charge(self, now: datetime, estimated_cost_cad: Decimal) -> None:
        key = f"{now:%Y-%m}"
        if key != self.month:
            self.month, self.spent_cad = key, Decimal("0")
        if self.spent_cad + estimated_cost_cad > self.monthly_limit_cad:
            raise BudgetExceeded(f"model budget {self.monthly_limit_cad} CAD for {key} would be exceeded")
        self.spent_cad += estimated_cost_cad


class BudgetExceeded(RuntimeError):
    pass


class ModelClient(Protocol):
    def complete(self, prompt: str) -> str: ...
    def estimate_cost_cad(self, prompt: str) -> Decimal: ...


def run_research(client: ModelClient, budget: Budget, prompt: str, now: datetime,
                 known_instruments: set[str], redact_terms: tuple[str, ...] = ()) -> tuple[ResearchNote | None, str]:
    """Returns (note, status). Never raises for model failures: research is optional."""
    safe = redact(prompt, redact_terms)
    try:
        budget.charge(now, client.estimate_cost_cad(safe))
    except BudgetExceeded as exc:
        return None, f"SKIPPED_BUDGET: {exc}"
    try:
        raw = client.complete(safe)
    except Exception as exc:  # outage must not affect deterministic controls
        return None, f"MODEL_UNAVAILABLE: {type(exc).__name__}"
    try:
        return parse_model_output(raw, known_instruments), f"OK sha256={sha256_hex(raw)[:16]}"
    except ResearchRejected as exc:
        return None, f"REJECTED: {exc}"
