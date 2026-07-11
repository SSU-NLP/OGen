import pytest
from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# Pydantic model defaults — field omitted entirely (regression test)
# ---------------------------------------------------------------------------

def test_chat_request_context_defaults_when_omitted():
    """Omitting 'context' key entirely must default to 'default'.
    This was the bug: missing field caused AttributeError → 500."""
    from main import ChatRequest
    req = ChatRequest(**{"message": "hi"})
    assert req.context == "default"


def test_ui_request_context_defaults_when_omitted():
    from main import UIRequest
    req = UIRequest(**{"query": "hi"})
    assert req.context == "default"


# ---------------------------------------------------------------------------
# GET /api/connect/status
# ---------------------------------------------------------------------------

def test_connect_status_returns_200(client):
    resp = client.get("/api/connect/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "connected" in data
    assert "node_count" in data


# ---------------------------------------------------------------------------
# POST /generate-ui — context_mode propagation
# ---------------------------------------------------------------------------

def test_generate_ui_passes_default_context(client, engine):
    mock_return = {"generated_spec": {"type": "Button", "props": {}}}
    with patch.object(engine, "reason", return_value=mock_return) as mock_reason:
        resp = client.post("/generate-ui", json={"query": "make a button"})
        assert resp.status_code == 200
        mock_reason.assert_called_once_with("make a button", context_mode="default")


def test_generate_ui_passes_nondefault_context(client, engine):
    mock_return = {"generated_spec": {"type": "Button", "props": {}}}
    with patch.object(engine, "reason", return_value=mock_return) as mock_reason:
        resp = client.post("/generate-ui", json={"query": "make a button", "context": "low-vision"})
        assert resp.status_code == 200
        mock_reason.assert_called_once_with("make a button", context_mode="low-vision")


# ---------------------------------------------------------------------------
# POST /chat/stream — context suffix bridge logic (core regression tests)
# ---------------------------------------------------------------------------

def _install_fake_astream(captured: list):
    """Returns an async generator that records inputs and immediately ends."""
    async def fake_astream(inputs, **kw):
        captured.append(inputs)
        return
        yield  # make it an async generator

    return fake_astream


def test_chat_stream_post_returns_200(client):
    """POST /chat/stream previously 500d because ChatRequest had no context field."""
    import main as m
    captured = []
    m.agent.astream = _install_fake_astream(captured)
    resp = client.post("/chat/stream", json={"message": "hi", "context": "default"})
    assert resp.status_code == 200


def test_chat_stream_default_context_no_suffix(client):
    """context='default' → message content is unchanged, no [context_mode:] appended."""
    import main as m
    captured = []
    m.agent.astream = _install_fake_astream(captured)
    client.post("/chat/stream", json={"message": "hello", "context": "default"})

    assert len(captured) == 1, "agent.astream was not called"
    content = captured[0]["messages"][0]["content"]
    assert content == "hello"
    assert "[context_mode:" not in content


def test_chat_stream_nondefault_context_appends_suffix(client):
    """context='low-vision' → [context_mode: low-vision] must appear in message."""
    import main as m
    captured = []
    m.agent.astream = _install_fake_astream(captured)
    client.post("/chat/stream", json={"message": "hello", "context": "low-vision"})

    assert len(captured) == 1, "agent.astream was not called"
    content = captured[0]["messages"][0]["content"]
    assert "[context_mode: low-vision]" in content


# ---------------------------------------------------------------------------
# thread_id propagation (conversation memory)
# ---------------------------------------------------------------------------

def _install_config_capturing_astream(configs: list):
    """async generator that records the `config` kwarg and ends immediately."""
    async def fake_astream(inputs, **kw):
        configs.append(kw.get("config"))
        return
        yield  # make it an async generator

    return fake_astream


def test_chat_request_thread_id_defaults_none():
    from main import ChatRequest
    req = ChatRequest(**{"message": "hi"})
    assert req.thread_id is None


def test_chat_stream_get_propagates_thread_id(client):
    """A supplied thread_id must flow into the agent's config so memory is keyed
    to the client session (not a fresh random thread per request)."""
    import main as m
    configs: list = []
    m.agent.astream = _install_config_capturing_astream(configs)
    client.get("/chat/stream?message=hi&context=default&thread_id=sess-abc")

    assert len(configs) == 1
    assert configs[0]["configurable"]["thread_id"] == "sess-abc"


def test_chat_stream_post_propagates_thread_id(client):
    import main as m
    configs: list = []
    m.agent.astream = _install_config_capturing_astream(configs)
    client.post(
        "/chat/stream",
        json={"message": "hi", "context": "default", "thread_id": "sess-xyz"},
    )

    assert len(configs) == 1
    assert configs[0]["configurable"]["thread_id"] == "sess-xyz"


# ---------------------------------------------------------------------------
# Survey: session-grouped results (responses organized by survey/session id)
# ---------------------------------------------------------------------------

def _post_vote(client, sid, trial_id, vote, ogen_side, ts, participant=None):
    return client.post("/survey/vote", json={
        "session_id": sid, "participant": participant or f"P-{sid}", "trial_id": trial_id,
        "category": "general", "ogen_side": ogen_side, "vote": vote,
        "request": f"req-{trial_id}", "ts": ts,
    })


def test_survey_sessions_groups_by_session_id(client, tmp_path, monkeypatch):
    import main as m
    monkeypatch.setattr(m, "_SURVEY_DIR", str(tmp_path))
    monkeypatch.setattr(m, "_SURVEY_FILE", str(tmp_path / "votes.jsonl"))

    # session s1: 2 answers (1 ogen-preferred, 1 tie); session s2: 1 answer (baseline)
    _post_vote(client, "s1", "t1", "A", "A", ts=100.0)  # vote==ogen_side -> ogen
    _post_vote(client, "s1", "t2", "tie", "B", ts=101.0)
    _post_vote(client, "s2", "t1", "A", "B", ts=200.0)  # vote!=ogen_side -> baseline

    sessions = client.get("/survey/sessions").json()["sessions"]
    assert [s["session_id"] for s in sessions] == ["s2", "s1"]  # newest (last_ts) first
    s1 = next(s for s in sessions if s["session_id"] == "s1")
    assert (s1["n"], s1["ogen"], s1["tie"], s1["baseline"]) == (2, 1, 1, 0)
    assert s1["first_ts"] == 100.0 and s1["last_ts"] == 101.0
    assert s1["participant"] == "P-s1"  # human label surfaced for the session row


def test_survey_session_detail_lists_answers_in_order(client, tmp_path, monkeypatch):
    import main as m
    monkeypatch.setattr(m, "_SURVEY_DIR", str(tmp_path))
    monkeypatch.setattr(m, "_SURVEY_FILE", str(tmp_path / "votes.jsonl"))

    _post_vote(client, "s1", "t2", "A", "A", ts=101.0)
    _post_vote(client, "s1", "t1", "B", "A", ts=100.0)
    _post_vote(client, "s2", "tX", "tie", "A", ts=999.0)

    body = client.get("/survey/session/s1").json()
    assert body["session_id"] == "s1"
    # only s1's rows, oldest-answered first, summary carries no specs
    assert [r["trial_id"] for r in body["responses"]] == ["t1", "t2"]
    assert "spec_a" not in body["responses"][0]
    assert body["responses"][0]["session_id"] == "s1"


def test_survey_session_unknown_404(client, tmp_path, monkeypatch):
    import main as m
    monkeypatch.setattr(m, "_SURVEY_DIR", str(tmp_path))
    monkeypatch.setattr(m, "_SURVEY_FILE", str(tmp_path / "votes.jsonl"))
    assert client.get("/survey/session/nope").status_code == 404
