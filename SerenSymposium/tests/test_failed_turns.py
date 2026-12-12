"""A turn that fails is kept (app.keep_failed, 11 Dec 2026): Chad hit his
usage limit, clicked away, and his message "disappears into the ether". The
only copy had been the composer of the window that sent it."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import seren_symposium
from seren_symposium import app as symposium
from seren_symposium.app import Turn, claude_answer
from seren_symposium.sessions import SessionStore

from test_claude_voice import config, flag, runs, stream          # noqa: F401 - runs is a fixture
from test_room import a_room, client as room_client, repos        # noqa: F401 - fixtures

LIMIT = "You've hit your 5-hour limit \u00b7 resets 2:40pm (America/Chicago)"


def test_a_message_that_meets_the_limit_is_in_the_chat(make_client, runs, monkeypatch):
    """The bug, as it happened: nothing of the window's is needed to keep it."""
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    monkeypatch.setenv("FAKE_CLAUDE_NO_TOOLS", "1")
    tc = make_client(config())
    sid = tc.post("/api/sessions", json={"folder": "den"}).json()["id"]
    note = tc.post(f"/api/sessions/{sid}/files", json={"name": "n.txt", "data": "aGk="}).json()

    error, saved = stream(tc, {"session": sid, "prompt": "a long careful message", "files": [note["name"]]})

    assert (error["type"], error["kept"], error["limit"], saved["type"]) == ("error", True, True, "saved")
    s = tc.get(f"/api/sessions/{sid}").json()
    asked, said = s["messages"]
    assert asked["content"] == "a long careful message" and asked["files"][0]["name"] == note["name"]
    assert said["content"] == "" and said["meta"]["failed"]["detail"] == LIMIT, "why, and never as the answer's words"
    assert s["title"] == "a long careful message"

    # asked again once it is over: the message goes as it was, and the answer takes the failure's place
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    stream(tc, {"session": sid, "retry": True})
    s = tc.get(f"/api/sessions/{sid}").json()
    assert [m["content"] for m in s["messages"]] == ["a long careful message", "Hello there"]
    assert "a long careful message" in runs()[-1]["prompt"]


def test_what_it_got_through_before_the_limit_is_kept_and_carried_on(make_client, runs, monkeypatch):
    tc = make_client(config())
    sid = tc.post("/api/sessions", json={"folder": "den"}).json()["id"]
    stream(tc, {"session": sid, "prompt": "hello"})
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    monkeypatch.setenv("FAKE_CLAUDE_SAY_FIRST", "Reading the code.")
    stream(tc, {"session": sid, "prompt": "fix it"})

    s = tc.get(f"/api/sessions/{sid}").json()
    said = s["messages"][-1]
    assert said["content"] == "Reading the code." and said["meta"]["failed"]["detail"] == LIMIT
    assert [x["kind"] for x in said["meta"]["steps"]][:2] == ["said", "tool"]
    assert "limit" not in json.dumps([x for x in said["meta"]["steps"]])

    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    stream(tc, {"session": sid, "prompt": "carry on"})
    last = runs()[-1]
    assert flag(last["argv"], "--resume") == s["claude"]["session"], "the same conversation"
    assert last["prompt"] == "carry on", "which ended its own turn, so it has all of it already"


def test_one_that_died_halfway_is_told_what_it_had_said(make_client, runs, monkeypatch):
    """No result line: the CLI fell over, and may not have written it down."""
    store_turn = {"role": "assistant", "content": "Reading the code.", "meta": {"failed": {"error": "x"}}}
    told = symposium.as_told(store_turn)
    assert told["stopped"] == "failed"
    words = symposium.claude_voice.handover([told], "carry on", resumed=True)
    assert words.startswith("Your last answer in this chat was cut off before it finished.")
    assert symposium.as_told({**store_turn, "content": ""})["content"] == "(no answer came back)"


def test_a_retry_that_fails_leaves_the_answer_it_would_have_replaced(make_client, runs, monkeypatch):
    tc = make_client(config())
    sid = tc.post("/api/sessions", json={"folder": "den"}).json()["id"]
    stream(tc, {"session": sid, "prompt": "hi"})
    before = tc.get(f"/api/sessions/{sid}").json()
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    events = stream(tc, {"session": sid, "retry": True})
    assert events[-1]["type"] == "error" and "kept" not in events[-1]
    after = tc.get(f"/api/sessions/{sid}").json()
    assert after["messages"] == before["messages"] and after["claude"] == before["claude"]


def test_something_of_ours_breaking_mid_turn_keeps_the_message_too(tmp_path, monkeypatch):
    store = SessionStore(tmp_path)
    sid = store.create(folder="den")["id"]

    async def broken(*a, **k):
        yield {"type": "chunk", "content": "so"}
        raise RuntimeError("a loose screw")
    monkeypatch.setattr(symposium.claude_voice, "events", broken)
    turn = Turn({}, sid, "hi", claude={"prompt": "hi", "resume": None, "model": "", "system_prompt": ""})

    async def collect():
        return [e async for e in claude_answer(config(), store, turn, set())]
    events = asyncio.run(collect())
    assert [e["type"] for e in events] == ["chunk", "error", "saved"] and "loose screw" in events[1]["detail"]
    assert store.get(sid)["messages"][0]["content"] == "hi"


def test_a_limit_everyone_shares_ends_the_round(room_client, repos, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    monkeypatch.setenv("FAKE_CLAUDE_NO_TOOLS", "1")
    sid = a_room(room_client, repos, "lodestar", "kitchen")
    events = stream(room_client, {"session": sid, "prompt": "thoughts?"})
    assert [e["seat"] for e in events if e["type"] == "seat"] == ["lodestar"], "the next would only hit it too"
    assert events[-1]["type"] == "round" and events[-1]["limited"] is True and events[-1]["not_asked"] == ["kitchen"]
    asked, said = room_client.get(f"/api/sessions/{sid}").json()["messages"]
    assert asked["content"] == "thoughts?" and said["seat"] == "lodestar" and said["meta"]["failed"]


def test_one_models_own_limit_does_not(room_client, repos, monkeypatch):
    """The villain is on Fable and the barmaid on Haiku: the barmaid still has things to say."""
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    monkeypatch.setenv("FAKE_CLAUDE_NO_TOOLS", "1")
    monkeypatch.setenv("FAKE_CLAUDE_LIMIT", "You've hit your Fable limit \u00b7 resets Nov 24, 7am (America/Chicago)")
    sid = a_room(room_client, repos, "lodestar", "kitchen")
    events = stream(room_client, {"session": sid, "prompt": "thoughts?"})
    assert [e["seat"] for e in events if e["type"] == "seat"] == ["lodestar", "kitchen"]
    msgs = room_client.get(f"/api/sessions/{sid}").json()["messages"]
    assert [m["content"] for m in msgs] == ["thoughts?", "", ""], "the message once, whoever failed first"


def test_the_window_gives_a_refused_message_back_to_its_own_chat():
    script = (Path(seren_symposium.__file__).parent / "ui" / "scripts.js").read_text(encoding="utf-8")
    give = script[script.index("function giveBack("):]
    assert "DRAFTS.set(sid" in give[:give.index("\n}\n")]
    assert not re.findall(r"giveBack\(ask, given\)", script), "every caller says whose it is"
