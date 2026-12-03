"""
seren_symposium.status
════════════════════════════════════════════════════════════════════════

The Backend tab, as "can I do things here right now?" (1 Dec 2026).

It used to be a card for every Seren service with a ping beside it - a
no-cors ping, which says only that SOMETHING answered (a 401, a 500, a login
page all showed green), for services most people who run Symposium do not
have. Chad, thinking of friends who are less technical than he is: the
answer is one card per thing you DO here - chat with Claude, chat with a
local model, draw, talk, listen - each with a real status and, when it is not
working, why, in plain words. The full picture of the cluster is the
Observatory's and Lodestar's; the tab links there.

Built from what Symposium already has, without asking anyone new: Lodestar's
own health (which splits "not there", "turned our key away" and "no model
loaded"), its capability map (which computer has which service installed),
Claude's last start-up report, the carabiner clipped here, the microphone.
Services started on demand (whisper, kokoro, comfy) count as ready when a
computer has them: idle is how they wait.

A card: {key, title, state: ok | warn | down | off, says, details: [lines], fix?}.
"""
from __future__ import annotations

from typing import Any, Optional

from .config import SymposiumConfig


def _card(key: str, title: str, state: str, says: str, details: Optional[list[str]] = None,
          fix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"key": key, "title": title, "state": state, "says": says,
                           "details": [d for d in details or [] if d]}
    if fix:
        out["fix"] = fix
    return out


def _on(caps: dict[str, Any], *services: str) -> list[str]:
    """The computers that have any of `services` installed, as Lodestar knows them."""
    nodes: list[str] = []
    for s in services:
        for n in caps.get(s) or []:
            if n not in nodes:
                nodes.append(str(n))
    return nodes


def _lodestar_down(lod: dict[str, Any]) -> Optional[tuple[str, str]]:
    """(says, fix) when Lodestar cannot be used at all, else None."""
    status = lod.get("status")
    if status == "unreachable":
        return (f"Can't reach Lodestar at {lod.get('url') or 'its address'}.",
                "Is it running? Its address is lodestar.url in seren-symposium.yaml.")
    if status == "unauthorized":
        return ("Lodestar answered, but turned Symposium's key away.",
                "Check lodestar.bearer_token in seren-symposium.yaml.")
    return None


def claude_card(cfg: SymposiumConfig, available: bool, init: dict[str, Any],
                clip: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not cfg.claude.enabled:
        return _card("claude", "Chatting with Claude", "off", "Turned off here.",
                     fix="claude.enabled in seren-symposium.yaml turns it back on.")
    if not available:
        return _card("claude", "Chatting with Claude", "down", "The claude program isn't on this computer.",
                     fix="Install Claude Code, sign in once from a terminal, then restart Symposium.")
    version = str(init.get("version") or "")
    details = [f"Claude Code {version}" if version else "",
               f"carabiner: {clip.get('carabiner') or 'claude'}, its sessions in {clip.get('project') or '-'}"
               if clip and not clip.get("error") else
               f"carabiner: {clip['error']}" if clip else "no carabiner clipped here (not needed to chat)"]
    servers = [s for s in init.get("mcp_servers") or [] if isinstance(s, dict)]
    broken = [f"{s.get('name')} ({s.get('status')})" for s in servers
              if s.get("status") and s.get("status") != "connected"]
    if servers:
        details.append(f"tools: {sum(1 for s in servers if s.get('status') == 'connected')} of "
                       f"{len(servers)} connected")
    if broken:
        return _card("claude", "Chatting with Claude", "warn",
                     "Claude answers, but some of its tools didn't connect last time.",
                     details + [f"not connected: {', '.join(broken)}"],
                     fix="Those servers may be down, or need signing in again (claude mcp list in a terminal).")
    return _card("claude", "Chatting with Claude", "ok",
                 "Claude answers here." if init else "Claude is here; it says more after its first answer.", details)


def local_card(lod: dict[str, Any], caps: dict[str, Any]) -> dict[str, Any]:
    down = _lodestar_down(lod)
    if down:
        return _card("local", "Chatting with a local model", "down", down[0], fix=down[1])
    nodes = _on(caps, "llama")
    where = f"installed on {', '.join(nodes)}" if nodes else ""
    if lod.get("status") == "no_inference":
        return _card("local", "Chatting with a local model", "warn",
                     "Lodestar answers, but no model is loaded to talk to.",
                     [where, str(lod.get("detail") or "")],
                     fix="Load a model from Lodestar's page (the whole cluster ↗ below).")
    return _card("local", "Chatting with a local model", "ok", "A local model is ready.", [where])


def pictures_card(lod: dict[str, Any], caps: dict[str, Any]) -> dict[str, Any]:
    down = _lodestar_down(lod)
    if down:
        return _card("pictures", "Drawing pictures", "down", down[0], fix=down[1])
    nodes = _on(caps, "comfy")
    if not nodes:
        return _card("pictures", "Drawing pictures", "down", "No computer in the cluster can draw pictures.",
                     fix="ComfyUI installed on a node (Starwright) is what draws.")
    return _card("pictures", "Drawing pictures", "ok",
                 f"Ready: {len(nodes)} computer{'s' if len(nodes) != 1 else ''} can draw.",
                 [f"on {', '.join(nodes)} - starts when a picture is asked for"])


def speech_card(cfg: SymposiumConfig, lod: dict[str, Any], caps: dict[str, Any]) -> dict[str, Any]:
    if not cfg.speech.enabled:
        return _card("speech", "Hearing answers read aloud", "off", "Turned off here.",
                     fix="speech.enabled in seren-symposium.yaml turns it on.")
    down = _lodestar_down(lod)
    if down:
        return _card("speech", "Hearing answers read aloud", "down", down[0], fix=down[1])
    nodes = _on(caps, "speaker", "kokoro")
    if not nodes:
        return _card("speech", "Hearing answers read aloud", "down", "No computer in the cluster has a voice installed.")
    return _card("speech", "Hearing answers read aloud", "ok", "Ready.",
                 [f"voice {cfg.speech.voice}" if cfg.speech.voice else "",
                  f"on {', '.join(nodes)} - starts when something is read out"])


def ears_card(cfg: SymposiumConfig, lod: dict[str, Any], caps: dict[str, Any], can_record: bool,
              mics: int) -> dict[str, Any]:
    if not cfg.ears.enabled:
        return _card("ears", "Talking instead of typing", "off", "Turned off here.",
                     fix="ears.enabled in seren-symposium.yaml turns it on.")
    if not can_record:
        return _card("ears", "Talking instead of typing", "down", "This computer can't record yet.",
                     fix="Symposium needs its ears extra installed (sounddevice).")
    if not mics:
        return _card("ears", "Talking instead of typing", "warn", "No microphone found.",
                     fix="Plug one in, then the ↻ in the Ears panel looks again.")
    down = _lodestar_down(lod)
    if down:
        return _card("ears", "Talking instead of typing", "down", down[0], fix=down[1])
    nodes = _on(caps, "whisper", "listener")
    if not nodes:
        return _card("ears", "Talking instead of typing", "down", "No computer in the cluster can turn speech into words.")
    return _card("ears", "Talking instead of typing", "ok", "Ready: hold to talk, or hold Ctrl+Space.",
                 [f"{mics} microphone{'s' if mics != 1 else ''} here",
                  f"words made on {', '.join(nodes)} - starts when you talk"])


def cards(cfg: SymposiumConfig, *, lodestar: dict[str, Any], caps: dict[str, Any], claude_ok: bool,
          init: dict[str, Any], clip: Optional[dict[str, Any]], can_record: bool, mics: int) -> list[dict[str, Any]]:
    """Every card, in the order the tab shows them."""
    return [claude_card(cfg, claude_ok, init, clip), local_card(lodestar, caps), pictures_card(lodestar, caps),
            ears_card(cfg, lodestar, caps, can_record, mics), speech_card(cfg, lodestar, caps)]
