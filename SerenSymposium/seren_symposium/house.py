"""
seren_symposium.house
════════════════════════════════════════════════════════════════════════

Pictures between this window and the house, both ways, by their bytes
(2 Dec 2026).

Symposium and the claude voice live on the person's desktop; the Workbench,
its gallery and Memory on another box. Two things kept failing, for one
reason - each side handed the other a PATH that only meant something on its
own machine:

  IN   a picture sent in a chat lives here, beside the session. Memory keeps
       a picture only from its own box's gallery (eidetic.sources), so
       remember(keep=[that path]) was refused, and nothing there could fetch
       it: Symposium answers on this machine's loopback only, on purpose.
  OUT  a picture of the house's named in an answer by its gallery address
       or its path there came out a dead link: fetched with no key (a 401),
       and the person's browser cannot open it either.

The rule that fixed both (Chad: "would it be better for symposium to take
bytes?"): the program that HOLDS the bytes carries them, and the model only
names which. So:

  share(...)          a file of this chat, carried to the house: through
                      Lodestar (Symposium's one road) to the gallery beside
                      Memory; the path there comes back for remember(keep=).
                      The claude voice asks for it with the window's own
                      tool, share_to_house (seren_symposium.permit).
  bring_gallery(...)  a gallery picture an answer names by address or path,
                      fetched through Lodestar's gallery route - with
                      Symposium's key - into the chat, the answer pointed at
                      the copy.
"""
from __future__ import annotations

import base64
import re
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from .attachments import sniff_image
from .config import SymposiumConfig
from .sessions import SessionStore

# Tests put a MockTransport here; nothing else should.
LODESTAR_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None
SHARE_MAX = 40 * 1024 * 1024

# A gallery picture named in an answer: the Workbench's own address
# (http://nuc:7255/gallery/<day>/<name>), Lodestar's (.../api/v1/gallery/<node>/<day>/<name>)
# or its path on that box (/mnt/.../gallery/<day>/<name>).
GALLERY_REF = re.compile(
    r"""(?P<ref>(?:https?://[^\s/)\]>"'`]+|(?<![\w:/.])/)[^\s)\]>"'`]*?gallery/(?:(?P<node>[A-Za-z0-9._-]+)/)?"""
    r"""(?P<day>\d{4}-\d{2}-\d{2})/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|gif)))""", re.I)


def lodestar_client(cfg: SymposiumConfig) -> httpx.AsyncClient:
    """A client for Lodestar with Symposium's key, for work done outside a
    request (an answer being kept)."""
    host = (urlparse(cfg.lodestar.url).hostname or "").lower()
    bearer = cfg.lodestar.resolve_bearer()
    return httpx.AsyncClient(base_url=cfg.lodestar.url.rstrip("/"), timeout=120.0, transport=LODESTAR_TRANSPORT,
                             trust_env=host not in ("127.0.0.1", "localhost", "::1", ""),
                             headers={"Authorization": f"Bearer {bearer}"} if bearer else {})


def find_file(store: SessionStore, sid: str, name: str) -> Optional[dict[str, Any]]:
    """A file of chat `sid` by the name it is stored under, or by the name it
    came with (the newest of that name) - {name, orig, path}."""
    s = store.get(sid)
    if s is None or not isinstance(name, str) or not name.strip():
        return None
    name = name.strip().replace("files/", "", 1)
    for m in reversed(s.get("messages") or []):
        for f in m.get("files") or []:
            if name in (f.get("name"), f.get("orig")):
                p = store.file_path(sid, f["name"])
                if p is not None:
                    return {"name": f["name"], "orig": f.get("orig") or f["name"], "path": p}
    p = store.file_path(sid, name)
    return {"name": name, "orig": name, "path": p} if p is not None else None


async def share(client: httpx.AsyncClient, store: SessionStore, sid: str, name: str,
                why: str = "") -> dict[str, Any]:
    """Carry one of this chat's pictures to the house's gallery beside Memory.
    {ok, path, node, day, file} - `path` is what remember(keep=[...]) takes -
    or {ok: false, error}."""
    f = find_file(store, sid, name)
    if f is None:
        return {"ok": False, "error": f"no file called {name!r} in this chat"}
    data = f["path"].read_bytes()
    if len(data) > SHARE_MAX:
        return {"ok": False, "error": f"{f['orig']} is over {SHARE_MAX // (1024 * 1024)} MB"}
    if not sniff_image(data):
        return {"ok": False, "error": f"{f['orig']} is not a picture; only pictures go to the gallery"}
    body = {"name": f["orig"], "data": base64.b64encode(data).decode("ascii"),
            "note": {"from": "symposium", "chat": sid, **({"why": why} if why else {})}}
    try:
        r = await client.post("/api/v1/gallery/keep", json=body, timeout=120.0)
    except httpx.HTTPError as ex:
        return {"ok": False, "error": f"Lodestar did not answer: {type(ex).__name__}"}
    try:
        out = r.json()
    except ValueError:
        out = {}
    if r.status_code != 200:
        return {"ok": False, "error": str((out or {}).get("detail") or (out or {}).get("error") or f"HTTP {r.status_code}")}
    return {"ok": True, **{k: out.get(k) for k in ("path", "node", "day", "file", "bytes")}}


async def bring_gallery(client: httpx.AsyncClient, store: SessionStore, sid: str,
                        answer: str) -> tuple[str, list[dict[str, Any]]]:
    """Gallery pictures the answer names - by address or by path on another
    box - fetched through Lodestar into the chat; the answer pointed at the
    copies: ![x](ref) and [x](ref) at files/<copy>, a bare ref shown as the
    picture. One that cannot be fetched stays as it was."""
    refs = {m.group("ref"): m for m in GALLERY_REF.finditer(answer)}
    if not refs:
        return answer, []
    nodes: list[str] = []
    try:
        r = await client.get("/api/v1/gallery", timeout=30.0)
        if r.status_code == 200:
            nodes = [n["node"] for n in (r.json() or {}).get("nodes") or [] if n.get("node") and not n.get("error")]
    except (httpx.HTTPError, ValueError):
        pass
    got: dict[str, dict[str, Any]] = {}
    for ref, m in list(refs.items())[:8]:
        host = (urlparse(ref).hostname or "") if ref.startswith("http") else ""
        named = m.group("node") if m.group("node") and m.group("node") != m.group("day") else ""
        tries = list(dict.fromkeys([n for n in (named, host) if n in nodes] + nodes))
        for node in tries:
            try:
                resp = await client.get(f"/api/v1/gallery/{node}/{m.group('day')}/{m.group('name')}", timeout=60.0)
            except httpx.HTTPError:
                continue
            kind = sniff_image(resp.content) if resp.status_code == 200 else None
            if kind:
                entry = store.add_file(sid, m.group("name"), resp.content, kind[0])
                if entry is not None:
                    got[ref] = entry
                break
    for ref, e in got.items():
        answer = answer.replace(f"]({ref})", f"](files/{e['name']})")
        # bare, outside inline code: shown as the picture itself
        answer = re.sub(rf"(?<![`(]){re.escape(ref)}(?!`)", f"![{e['orig']}](files/{e['name']})", answer)
    return answer, list(got.values())
