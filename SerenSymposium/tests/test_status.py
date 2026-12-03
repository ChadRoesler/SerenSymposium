"""The Backend tab as "can I do things here right now?" (1 Dec 2026): one
card per thing you do in Symposium, with a real status and, when it does not
work, why in plain words - not a ping per service that turns green for a 401."""
from __future__ import annotations

import httpx

from seren_symposium import status
from seren_symposium.config import SymposiumConfig

OK = {"url": "http://lodestar", "reachable": True, "status": "ok", "detail": "inference on spark"}
CAPS = {"llama": ["spark"], "comfy": ["spark", "xavier32"], "whisper": ["xavier16"], "speaker": ["spark"]}


def by_key(cards):
    return {c["key"]: c for c in cards}


def cfg(**on) -> SymposiumConfig:
    c = SymposiumConfig()
    c.ears.enabled = on.get("ears", True)
    c.speech.enabled = on.get("speech", True)
    return c


def test_everything_ready_says_so():
    init = {"version": "2.1.329", "mcp_servers": [{"name": "wren-workbench", "status": "connected"}]}
    got = by_key(status.cards(cfg(), lodestar=OK, caps=CAPS, claude_ok=True, init=init,
                              clip={"carabiner": "claude", "project": "D:/x"}, can_record=True, mics=1))
    assert {k: c["state"] for k, c in got.items()} == \
        {"claude": "ok", "local": "ok", "pictures": "ok", "ears": "ok", "speech": "ok"}
    assert "Claude Code 2.1.329" in got["claude"]["details"] and "tools: 1 of 1 connected" in got["claude"]["details"]
    assert "2 computers can draw" in got["pictures"]["says"]


def test_each_way_of_not_working_says_why_in_plain_words():
    gone = {"url": "http://lodestar:6361", "reachable": False, "status": "unreachable"}
    got = by_key(status.cards(cfg(), lodestar=gone, caps={}, claude_ok=False, init={}, clip=None,
                              can_record=True, mics=1))
    assert got["claude"]["state"] == "down" and "isn't on this computer" in got["claude"]["says"]
    assert got["local"]["state"] == "down" and "http://lodestar:6361" in got["local"]["says"] and got["local"]["fix"]
    assert got["pictures"]["state"] == got["ears"]["state"] == got["speech"]["state"] == "down"

    locked = {**OK, "status": "unauthorized"}
    assert "key away" in by_key(status.cards(cfg(), lodestar=locked, caps=CAPS, claude_ok=True, init={}, clip=None,
                                             can_record=True, mics=1))["local"]["says"]
    idle = {**OK, "status": "no_inference", "detail": "no node is serving llama"}
    local = status.local_card(idle, CAPS)
    assert local["state"] == "warn" and "no model is loaded" in local["says"]

    init = {"mcp_servers": [{"name": "wren-workbench", "status": "failed"}, {"name": "x", "status": "connected"}]}
    claude = status.claude_card(cfg(), True, init, None)
    assert claude["state"] == "warn" and "wren-workbench (failed)" in claude["details"][-1]
    assert status.pictures_card(OK, {"llama": ["spark"]})["state"] == "down", "no computer has comfy"
    assert status.ears_card(cfg(), OK, CAPS, True, 0)["says"] == "No microphone found."
    assert status.ears_card(cfg(), OK, CAPS, False, 0)["state"] == "down"


def test_what_is_turned_off_says_so_not_broken():
    got = by_key(status.cards(cfg(ears=False, speech=False), lodestar=OK, caps=CAPS, claude_ok=True, init={},
                              clip=None, can_record=False, mics=0))
    assert got["ears"]["state"] == got["speech"]["state"] == "off"


def test_the_route_brings_it_together(make_client):
    client = make_client()
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        if req.url.path == "/health":
            return httpx.Response(200, json={"ok": True})
        if req.url.path == "/api/v1/chat/health":
            return httpx.Response(200, json={"ok": True, "node": "spark"})
        if req.url.path == "/api/v1/cluster/capabilities":
            return httpx.Response(200, json={"capabilities": CAPS})
        return httpx.Response(404)
    client.app.state.client = httpx.AsyncClient(base_url="http://lodestar", transport=httpx.MockTransport(handler))
    got = client.get("/api/status").json()
    assert got["lodestar"]["status"] == "ok"
    assert [c["key"] for c in got["cards"]] == ["claude", "local", "pictures", "ears", "speech"]
    assert by_key(got["cards"])["pictures"]["state"] == "ok"
    assert "/api/v1/cluster/capabilities" in seen

    down = make_client()                            # the fixture's Lodestar refuses every connection
    cards = by_key(down.get("/api/status").json()["cards"])
    assert cards["local"]["state"] == "down" and cards["pictures"]["state"] == "down"
