"""What the window sets is kept beside the chats, not in the yaml - so the
reinstall that rewrites the yaml cannot put it back. Laid over the yaml at
start; sparse until something is changed; projects taken over on the first
change to one."""
from __future__ import annotations

import json

from seren_symposium.config import FolderPreset, SymposiumConfig


def config(tmp_path, **ui) -> SymposiumConfig:
    cfg = SymposiumConfig()
    cfg.sessions.dir = str(tmp_path / "sessions")
    cfg.claude.name = "wren"                                       # as Starwright wrote it
    cfg.folders = [FolderPreset(name="Main", voice="claude"), FolderPreset(name="music", temperature=0.9)]
    for k, v in ui.items():
        setattr(cfg.ui, k, v)
    return cfg


def names(tc):
    return [f["name"] for f in tc.get("/api/config").json()["folders"]]


def test_the_yaml_shows_through_until_the_window_changes_it(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    c = tc.get("/api/config").json()
    assert (c["you"], c["claude"]["name"]) == ("you", "wren")
    assert not (tmp_path / "symposium-prefs.json").exists(), "nothing changed, nothing written"

    r = tc.patch("/api/prefs", json={"you": " Alex ", "claude_name": "Sam"})
    assert r.json() == {"you": "Alex", "claude_name": "Sam", "confirm_destructive": True}
    assert json.loads((tmp_path / "symposium-prefs.json").read_text(encoding="utf-8")) == \
        {"you": "Alex", "claude_name": "Sam"}


def test_a_reinstall_does_not_undo_what_the_window_set(make_client, tmp_path):
    make_client(config(tmp_path)).patch("/api/prefs", json={"claude_name": "Sam", "confirm_destructive": False})
    # The reinstall: a fresh yaml, the old name in it, the app started again.
    c = make_client(config(tmp_path)).get("/api/config").json()
    assert c["claude"]["name"] == "Sam" and c["confirm_destructive"] is False


def test_bad_app_settings_are_refused(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    assert tc.patch("/api/prefs", json={"you": "  "}).status_code == 400
    assert tc.patch("/api/prefs", json={"lodestar": "http://elsewhere"}).status_code == 400
    assert tc.patch("/api/prefs", json={"confirm_destructive": "no"}).status_code == 400
    assert tc.patch("/api/prefs", json={}).status_code == 400


def test_how_what_was_sent_mid_answer_goes_is_set_for_every_chat_and_for_one(make_client, tmp_path):
    """Chad, 17 Nov 2026: one reply per waiting message "causes a stutter";
    "meld was the word I was missing ... they should also be a per chat with a
    default setting as well". Every chat's default is the window's to set
    (kept in the prefs), a chat's own goes over it, and blank means the
    default again. The melding itself is the window's (ui/scripts.js, QUEUE)."""
    tc = make_client(config(tmp_path))
    assert tc.get("/api/config").json()["queue"] == "meld", "melded unless you say otherwise"
    assert tc.patch("/api/prefs", json={"queue": "hold"}).status_code == 200
    assert tc.get("/api/config").json()["queue"] == "hold"
    assert make_client(config(tmp_path)).get("/api/config").json()["queue"] == "hold", "a reinstall leaves it alone"
    for bad in ("melt", "", True, None, ["each"]):
        assert tc.patch("/api/prefs", json={"queue": bad}).status_code == 400, bad

    sid = tc.post("/api/sessions", json={"settings": {"queue": "each"}}).json()["id"]
    assert tc.get(f"/api/sessions/{sid}").json()["settings"]["queue"] == "each"
    assert tc.patch(f"/api/sessions/{sid}", json={"settings": {"queue": "melt"}}).status_code == 400
    assert tc.patch(f"/api/sessions/{sid}", json={"settings": {"queue": True}}).status_code == 400
    # blank: no opinion, so every chat's shows through again
    assert "queue" not in tc.patch(f"/api/sessions/{sid}", json={"settings": {"queue": None}}).json()["settings"]
    assert "queue" not in tc.post("/api/sessions", json={}).json()["settings"]


def test_a_new_project_is_kept_and_the_yaml_ones_come_along(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    r = tc.post("/api/projects", json={"name": "art", "voice": "claude", "temperature": 0.7})
    assert r.status_code == 201 and r.json()["temperature"] == 0.7
    assert names(tc) == ["Main", "music", "art"]
    # restarted on a yaml that knows nothing of art
    assert names(make_client(config(tmp_path))) == ["Main", "music", "art"]
    assert tc.post("/api/projects", json={"name": "art"}).status_code == 400, "already there"
    assert tc.post("/api/projects", json={"name": " "}).status_code == 400
    assert tc.post("/api/projects", json={"name": "x", "voice": "gpt"}).status_code == 400
    assert tc.post("/api/projects", json={"name": "x", "colour": "red"}).status_code == 400


def test_projects_go_in_the_order_they_are_put(make_client, tmp_path):
    """1 Dec 2026, Chad: "re-ordering projects, so that i can keep specific
    ones up top". The ones named go first, in that order; the rest keep
    theirs after; a name only chats use gets a place too; and it is kept."""
    tc = make_client(config(tmp_path))
    tc.post("/api/projects", json={"name": "art"})
    tc.post("/api/sessions", json={"folder": "campaign"})          # a project only a chat knows
    assert names(tc) == ["Main", "music", "art"]
    r = tc.post("/api/projects/order", json={"order": ["campaign", "art"]})
    assert r.status_code == 200 and r.json()["order"] == ["campaign", "art", "Main", "music"]
    assert names(tc) == ["campaign", "art", "Main", "music"]
    kept = json.loads((tmp_path / "symposium-prefs.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in kept["projects"]] == ["campaign", "art", "Main", "music"], "kept beside the chats"
    assert make_client(config(tmp_path)).get("/api/config").json()["folders"][0]["name"] == "campaign", "after a restart too"
    for bad in ({"order": "art"}, {"order": ["art", 3]}, {"order": [" "]}, {}):
        assert tc.post("/api/projects/order", json=bad).status_code == 400, bad


def test_a_yaml_project_renamed_stays_renamed_and_takes_its_chats(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    sid = tc.post("/api/sessions", json={"folder": "music"}).json()["id"]
    r = tc.patch("/api/projects", json={"name": "music", "rename": "songs"})
    assert r.json()["moved"] == 1 and r.json()["temperature"] == 0.9, "its settings go with it"
    assert tc.get(f"/api/sessions/{sid}").json()["folder"] == "songs"
    assert names(make_client(config(tmp_path))) == ["Main", "songs"], "music does not come back"


def test_a_project_renamed_onto_another_merges_into_it(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    sid = tc.post("/api/sessions", json={"folder": "music"}).json()["id"]
    r = tc.patch("/api/projects", json={"name": "music", "rename": "Main"})
    assert r.json()["voice"] == "claude", "the one it went into keeps its settings"
    assert names(tc) == ["Main"]
    assert tc.get(f"/api/sessions/{sid}").json()["folder"] == "Main"


def test_a_projects_settings_change_and_drop_back(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    tc.patch("/api/projects", json={"name": "music", "set": {"system_prompt": "Be brief.", "max_tokens": 256}})
    tc.patch("/api/projects", json={"name": "music", "set": {"temperature": None}})
    music = next(f for f in tc.get("/api/config").json()["folders"] if f["name"] == "music")
    assert (music["system_prompt"], music["max_tokens"], music["temperature"]) == ("Be brief.", 256, None)
    assert tc.patch("/api/projects", json={"name": "music", "set": {"temperature": "hot"}}).status_code == 400


def test_a_project_removed_leaves_its_chats_loose(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    sid = tc.post("/api/sessions", json={"folder": "music"}).json()["id"]
    assert tc.post("/api/projects/remove", json={"name": "music"}).json() == {"removed": "music", "moved": 1}
    assert tc.get(f"/api/sessions/{sid}").json()["folder"] == ""
    assert names(tc) == ["Main"]
    assert tc.post("/api/projects/remove", json={"name": "music"}).status_code == 404


def test_a_broken_prefs_file_is_left_alone_and_the_yaml_stands(make_client, tmp_path):
    (tmp_path / "symposium-prefs.json").write_text("{not json", encoding="utf-8")
    c = make_client(config(tmp_path)).get("/api/config").json()
    assert c["claude"]["name"] == "wren" and [f["name"] for f in c["folders"]] == ["Main", "music"]
    assert (tmp_path / "symposium-prefs.json").read_text(encoding="utf-8") == "{not json"


def test_a_new_project_starts_from_the_defaults(make_client, tmp_path):
    tc = make_client(config(tmp_path))
    assert tc.get("/api/config").json()["project_defaults"] == {}
    r = tc.patch("/api/prefs", json={"project_defaults": {"voice": "claude", "model": "opus",
                                                          "system_prompt": "", "temperature": None}})
    assert r.status_code == 200 and r.json()["project_defaults"] == {"voice": "claude", "model": "opus"}
    assert tc.get("/api/config").json()["project_defaults"] == {"voice": "claude", "model": "opus"}

    made = tc.post("/api/projects", json={"name": "art"}).json()
    assert (made["voice"], made["model"]) == ("claude", "opus"), "left out: the defaults fill it"
    own = tc.post("/api/projects", json={"name": "code", "voice": "lodestar", "model": ""}).json()
    assert own["voice"] == "lodestar" and own["model"] in ("", None), "sent, even blank: its own"
    assert tc.patch("/api/prefs", json={"project_defaults": {"voice": "parrot"}}).status_code == 400
    assert tc.patch("/api/prefs", json={"project_defaults": {"colour": "blue"}}).status_code == 400
    # kept like every other window setting
    assert make_client(config(tmp_path)).get("/api/config").json()["project_defaults"]["model"] == "opus"
