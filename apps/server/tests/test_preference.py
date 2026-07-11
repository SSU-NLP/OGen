"""Preference aggregation — network-free unit test on synthetic votes."""
from eval.scoring.preference import aggregate_preferences


def _v(trial, vote, ogen_side, sess="s1"):
    return {"trial_id": trial, "vote": vote, "ogen_side": ogen_side,
            "request": trial, "session_id": sess, "category": "general"}


def test_aggregate_basic_winrate_and_ties():
    votes = [
        _v("g-login", "A", "A"),     # ogen win (ogen was A, voted A)
        _v("g-login", "B", "A"),     # baseline win (ogen was A, voted B)
        _v("g-login", "A", "A"),     # ogen win
        _v("g-pricing", "tie", "B"), # tie
        _v("g-pricing", "B", "B"),   # ogen win (ogen was B, voted B)
    ]
    m = aggregate_preferences(votes)
    assert m["n"] == 5
    assert m["ogen_wins"] == 3
    assert m["baseline_wins"] == 1
    assert m["ties"] == 1
    assert m["win_rate"] == round(3 / 4, 4)        # decisive = 4
    assert m["by_task"]["g-login"] == {"request": "g-login", "ogen": 2, "tie": 0, "base": 1}
    assert m["by_task"]["g-pricing"]["tie"] == 1
    assert 0.0 <= m["sign_p"] <= 1.0


def test_aggregate_empty_is_safe():
    m = aggregate_preferences([])
    assert m["n"] == 0 and m["win_rate"] is None and m["sign_p"] is None


def test_sessions_counted():
    votes = [_v("g-login", "A", "A", "s1"), _v("g-login", "A", "A", "s2")]
    assert aggregate_preferences(votes)["sessions"] == 2
