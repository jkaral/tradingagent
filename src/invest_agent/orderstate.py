"""Order state machine. Transitions not listed here are rejected."""

from __future__ import annotations

from .schemas import OrderState as S

TRANSITIONS: dict[S, frozenset[S]] = {
    S.PROPOSED: frozenset({S.VALIDATED, S.REJECTED, S.EXPIRED}),
    S.VALIDATED: frozenset({S.AWAITING_APPROVAL, S.REJECTED, S.EXPIRED}),
    S.AWAITING_APPROVAL: frozenset({S.APPROVED, S.REJECTED, S.EXPIRED}),
    S.APPROVED: frozenset({S.SUBMITTING, S.EXPIRED, S.REJECTED}),
    # SUBMITTING -> REJECTED covers "blocked locally before anything was sent"
    S.SUBMITTING: frozenset({S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.REJECTED, S.SUBMISSION_UNKNOWN}),
    S.SUBMISSION_UNKNOWN: frozenset({
        S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.REJECTED, S.CANCELLED, S.EXPIRED,
        S.FROZEN_FOR_REVIEW, S.SUBMITTING,  # SUBMITTING only after broker confirms absence AND dedupes
    }),
    S.ACKNOWLEDGED: frozenset({S.PARTIALLY_FILLED, S.FILLED, S.CANCEL_PENDING, S.CANCELLED, S.EXPIRED, S.REJECTED}),
    S.PARTIALLY_FILLED: frozenset({S.PARTIALLY_FILLED, S.FILLED, S.CANCEL_PENDING, S.CANCELLED, S.EXPIRED}),
    S.CANCEL_PENDING: frozenset({S.CANCEL_PENDING, S.CANCELLED, S.FILLED, S.EXPIRED}),
    S.FROZEN_FOR_REVIEW: frozenset({
        S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.CANCELLED, S.REJECTED, S.EXPIRED,
    }),
    S.FILLED: frozenset(),
    S.CANCELLED: frozenset(),
    S.REJECTED: frozenset(),
    S.EXPIRED: frozenset(),
}

OPEN_STATES = frozenset({S.SUBMITTING, S.SUBMISSION_UNKNOWN, S.ACKNOWLEDGED, S.PARTIALLY_FILLED,
                         S.CANCEL_PENDING, S.FROZEN_FOR_REVIEW})


class IllegalTransition(RuntimeError):
    pass


def check(from_state: S | None, to_state: S) -> None:
    if from_state is None:
        if to_state not in (S.PROPOSED, S.SUBMITTING):
            raise IllegalTransition(f"cannot create order in {to_state}")
        return
    if to_state not in TRANSITIONS[from_state]:
        raise IllegalTransition(f"{from_state} -> {to_state} not allowed")
