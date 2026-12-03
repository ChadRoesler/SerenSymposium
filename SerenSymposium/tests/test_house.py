"""Pictures between the window and the house, by their bytes (2 Dec 2026).
IN: a picture sent in a chat lives on the desktop, out of Memory's reach -
share_to_house carries it through Lodestar to the gallery beside Memory.
OUT: a gallery picture named in an answer by its address or its path on
another box was a dead link - it is fetched through Lodestar into the chat."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys

import httpx
import pytest

from seren_symposium import house, permit
from seren_symposium.config import SymposiumConfig
from seren_symposium.sessions import SessionStore

PNG = bytes.fromhex("89504e470d0a1a0a") + b"\x00" * 40


def lodestar(seen):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, req.headers.get("authorization"),
                     json.loads(req.content) if req.method == "POST" and req.content else None))
        p = req.url.path
        if p == "/api/v1/gallery/keep":
            body = json.loads(req.content)
            assert base64.b64decode(body["data"]) == PNG
            return httpx.Response(200, json={"node": "nuc", "ok": True, "day": "2026-12-02",
                                             "path": "/mnt/g/2026-12-02/120000-kept-cellar.png",
                                             "file": "120000-kept-cellar.png", "bytes": len(PNG)})
        if p == "/api/v1/gallery":
            return httpx.Response(200, json={"nodes": [{"node": "nuc", "days": [{"day": "2026-12-02", "pictures": 1}]}]})
        if p == "/api/v1/gallery/nuc/2026-12-02/120000-7-cellar.png":
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        return httpx.Response(404, json={"detail": "no such picture"})
    return handler


@pytest.fixture
def store(tmp_path):
    s = SessionStore(tmp_path / "sessions")
    chat = s.create(folder="", title="t")
    entry = s.add_file(chat["id"], "cellar.png", PNG, "image/png")
    s.record(chat["id"], "look at this", "I see it", {}, files=[entry])
    notes = s.add_file(chat["id"], "notes.txt", b"hello", "text/plain")
    s.record(chat["id"], "and my notes", "read them", {}, files=[notes])
    return s, chat["id"], entry


def test_a_picture_of_this_chat_is_carried_to_the_house(store):
    s, sid, entry = store
    seen = []

    async def go():
        async with httpx.AsyncClient(base_url="http://lodestar", transport=httpx.MockTransport(lodestar(seen)),
                                     headers={"Authorization": "Bearer k"}) as c:
            by_orig = await house.share(c, s, sid, "cellar.png", "Brann's cellar")
            by_stored = await house.share(c, s, sid, entry["name"])
            not_pic = await house.share(c, s, sid, "notes.txt")
            nope = await house.share(c, s, sid, "ghost.png")
            return by_orig, by_stored, not_pic, nope
    by_orig, by_stored, not_pic, nope = asyncio.run(go())
    assert by_orig["ok"] and by_orig["path"] == "/mnt/g/2026-12-02/120000-kept-cellar.png" and by_orig["node"] == "nuc"
    assert by_stored["ok"], "by the name it is stored under, too"
    method, path, auth, body = seen[0]
    assert (method, path, auth) == ("POST", "/api/v1/gallery/keep", "Bearer k")
    assert body["note"] == {"from": "symposium", "chat": sid, "why": "Brann's cellar"} and body["name"] == "cellar.png"
    assert not not_pic["ok"] and "not a picture" in not_pic["error"]
    assert not nope["ok"] and "no file called" in nope["error"]


def test_a_gallery_picture_named_in_an_answer_comes_into_the_chat(store):
    s, sid, _ = store
    seen = []
    answer = ("Here: ![the cellar](http://nuc:7255/gallery/2026-12-02/120000-7-cellar.png)\n\n"
              "and it is also at /mnt/nvme/seren/wren/stores/workbench/gallery/2026-12-02/120000-7-cellar.png - "
              "and `/mnt/nvme/x/gallery/2026-12-02/120000-7-cellar.png` stays code. "
              "A gone one: http://nuc:7255/gallery/2026-12-02/gone.png")

    async def go():
        async with httpx.AsyncClient(base_url="http://lodestar", transport=httpx.MockTransport(lodestar(seen))) as c:
            return await house.bring_gallery(c, s, sid, answer)
    out, found = asyncio.run(go())
    assert found and all(f["name"].endswith("120000-7-cellar.png") for f in found)
    names = {f["name"] for f in found}
    assert "![the cellar](files/" in out and "http://nuc:7255/gallery/2026-12-02/120000-7-cellar.png" not in out
    assert "/mnt/nvme/seren/wren/stores/workbench/gallery/2026-12-02/120000-7-cellar.png" not in out, "the bare path is shown"
    assert "`/mnt/nvme/x/gallery/2026-12-02/120000-7-cellar.png`" in out, "inside code it is left alone"
    assert "http://nuc:7255/gallery/2026-12-02/gone.png" in out, "one that cannot be fetched stays as it was"
    assert any(p == "/api/v1/gallery/nuc/2026-12-02/120000-7-cellar.png" for _, p, _, _ in seen)
    assert all(s.file_path(sid, n) for n in names)


def test_an_answer_with_no_gallery_picture_is_left_alone(store):
    s, sid, _ = store

    async def go():
        async with httpx.AsyncClient(base_url="http://lodestar", transport=httpx.MockTransport(lodestar([]))) as c:
            return await house.bring_gallery(c, s, sid, "nothing here, https://example.com/gallery/cats.png")
    assert asyncio.run(go()) == ("nothing here, https://example.com/gallery/cats.png", [])


def test_the_window_tool_names_the_file_and_symposium_carries_it(monkeypatch):
    """share_to_house in the window's own MCP server: listed beside permit,
    and a call posts {ticket, file} to Symposium's /api/permit/share."""
    listed = permit.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert [t["name"] for t in listed["result"]["tools"]] == ["permit", "share_to_house"]
    sent = {}

    class Resp:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return self.body

    def fake_urlopen(req, timeout=0):
        sent.update(url=req.full_url, body=json.loads(req.data))
        return Resp(json.dumps({"ok": True, "path": "/mnt/g/x.png"}).encode())
    monkeypatch.setenv(permit.URL_ENV, "http://127.0.0.1:7271/api/permit")
    monkeypatch.setenv(permit.TICKET_ENV, "t-1")
    monkeypatch.setattr(permit.urllib.request, "urlopen", fake_urlopen)
    got = permit.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                         "params": {"name": "share_to_house", "arguments": {"file": "cellar.png"}}})
    assert sent == {"url": "http://127.0.0.1:7271/api/permit/share", "body": {"ticket": "t-1", "file": "cellar.png", "why": ""}}
    assert json.loads(got["result"]["content"][0]["text"])["path"] == "/mnt/g/x.png" and got["result"]["isError"] is False


def test_an_answer_naming_a_gallery_picture_is_kept_with_the_picture(make_client, tmp_path, monkeypatch):
    """Through a real turn: the answer says where on the NUC its picture is;
    the chat keeps the picture itself, and the answer points at it."""
    from pathlib import Path
    fake = str(Path(__file__).with_name("fake_claude.py"))
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", "Drew it: ![cellar](http://nuc:7255/gallery/2026-12-02/120000-7-cellar.png)")
    monkeypatch.setenv("FAKE_CLAUDE_NO_TOOLS", "1")
    monkeypatch.setattr(house, "LODESTAR_TRANSPORT", httpx.MockTransport(lodestar([])))
    cfg = SymposiumConfig()
    cfg.sessions.dir = str(tmp_path / "sessions")
    cfg.claude.command = [sys.executable, fake]
    tc = make_client(cfg)
    sid = tc.post("/api/sessions", json={"folder": "", "settings": {"voice": "claude"}}).json()["id"]
    assert tc.post("/api/chat/stream", json={"session": sid, "prompt": "draw me the cellar"}).status_code == 200
    said = tc.get(f"/api/sessions/{sid}").json()["messages"][-1]
    assert said["content"].startswith("Drew it: ![cellar](files/") and "nuc:7255" not in said["content"]
    assert said["files"] and tc.get(f"/api/sessions/{sid}/files/{said['files'][0]['name']}").content == PNG


def test_share_is_refused_without_a_turn_asking(make_client):
    tc = make_client(SymposiumConfig())
    assert tc.post("/api/permit/share", json={"ticket": "nobody", "file": "x.png"}).json()["ok"] is False


def test_a_turn_is_given_the_tool_and_a_side_copy_is_not(make_client, tmp_path, monkeypatch):
    """A real turn may use share_to_house without asking; the picture panel's
    side copy is allowed nothing, this included. The window's server loads
    from the start, so the tool is in the list."""
    from pathlib import Path
    from seren_symposium import claude_voice
    log = tmp_path / "runs.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_NO_TOOLS", "1")
    cfg = SymposiumConfig()
    cfg.sessions.dir = str(tmp_path / "sessions")
    cfg.claude.command = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
    tc = make_client(cfg)
    sid = tc.post("/api/sessions", json={"folder": "", "settings": {"voice": "claude"}}).json()["id"]
    tc.post("/api/chat/stream", json={"session": sid, "prompt": "hi"})
    argv = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["argv"]
    assert "mcp__symposium__share_to_house" in argv[argv.index("--allowedTools") + 1:]
    assert json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["symposium"]["alwaysLoad"] is True
    side = claude_voice.argv(cfg.claude, resume="1326de2a-f02c-471b-a6d3-b1ca639305af", new_id="x", ask=True,
                             allow=[], own_tools=False, fork=True)
    assert "--allowedTools" not in side, "a side copy is allowed nothing"
