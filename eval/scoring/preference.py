"""Pure aggregation for the human-preference study (OGen vs md+LLM). No I/O.

A vote row has: ``vote`` ('A'|'tie'|'B'), ``ogen_side`` ('A'|'B' — which blind panel was OGen),
``trial_id``, ``request``, ``session_id``. OGen is preferred when ``vote == ogen_side``."""
from __future__ import annotations

from .stats import sign_test_p


def _outcome(v: dict) -> int:
    """+1 = OGen preferred, -1 = baseline preferred, 0 = tie/undecided."""
    vote = v.get("vote")
    if vote == "tie" or vote not in ("A", "B"):
        return 0
    return 1 if vote == v.get("ogen_side") else -1


def aggregate_preferences(votes: list[dict]) -> dict:
    """Overall + per-task OGen-vs-baseline preference. `votes` is the set to analyze
    (caller filters category). Win-rate is over decisive (non-tie) votes; sign test too."""
    outcomes = [_outcome(v) for v in votes]
    ogen_wins = sum(1 for o in outcomes if o > 0)
    baseline_wins = sum(1 for o in outcomes if o < 0)
    ties = sum(1 for o in outcomes if o == 0)
    decisive = ogen_wins + baseline_wins

    by_task: dict = {}
    for v in votes:
        t = by_task.setdefault(v.get("trial_id", "?"),
                               {"request": v.get("request"), "ogen": 0, "tie": 0, "base": 0})
        o = _outcome(v)
        t["ogen" if o > 0 else "base" if o < 0 else "tie"] += 1

    return {
        "n": len(votes),
        "sessions": len({v.get("session_id") for v in votes}),
        "ogen_wins": ogen_wins,
        "ties": ties,
        "baseline_wins": baseline_wins,
        "win_rate": round(ogen_wins / decisive, 4) if decisive else None,
        "sign_p": sign_test_p(outcomes) if decisive else None,
        "by_task": by_task,
    }
