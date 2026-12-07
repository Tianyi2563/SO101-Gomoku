"""End-to-end smoke test for the JARVIS backend (no extra dependencies).

Start the server first:
    python -m webapp.server --port 8766 --mock
Then:
    python webapp/smoke_test.py
    # or point it at another port:
    JARVIS_URL=http://127.0.0.1:8765 python webapp/smoke_test.py
"""
import json
import os
import time
import urllib.request

BASE = os.environ.get("JARVIS_URL", "http://127.0.0.1:8766").rstrip("/")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def post(type_, payload):
    data = json.dumps({"type": type_, "payload": payload}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        BASE + "/api/command",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    health = get("/api/health")
    assert health["ok"], health
    print("health ok", health)

    state = get("/api/state")
    assert state["robot"]["connected"], state["robot"]
    assert state["board"]["size"] == 3
    print("initial state ok")

    result = post("start_game", {"mode": "ai_vs_ai", "size": 3, "first": 1})
    assert result["ok"], result
    time.sleep(4.5)
    state = get("/api/state")
    assert state["board"]["moves"] >= 1, state["board"]
    print("ai_vs_ai moves", state["board"]["moves"])

    post("reset_game", {})
    result = post("start_game", {"mode": "leader", "size": 3, "first": 2})
    assert result["ok"], result
    state = get("/api/state")
    assert state["board"]["turn"] == 2, state["board"]
    result = post("human_move", {"row": 1, "col": 1})
    assert result["ok"], result
    time.sleep(2.5)
    state = get("/api/state")
    assert state["board"]["moves"] >= 2, state["board"]
    print("leader mode moves", state["board"]["moves"])

    result = post("voice_text", {"text": "最帅的是谁"})
    assert result["ok"] and "助教" in result.get("reply", ""), result
    print("voice easter egg ok")

    result = post("cheat_event", {"level": 1})
    assert result["ok"] and result["level"] == 1, result
    print("cheat event ok")

    result = post("capture_photo", {"camera": "front"})
    assert result["ok"], result
    print("photo ok", result.get("path"))

    result = post("start_game", {"mode": "ai_vs_ai", "size": 15, "first": 1})
    assert result["ok"], result
    state = get("/api/state")
    assert state["board"]["size"] == 15, state["board"]
    assert len(state["board"]["cells"]) == 15
    print("gomoku board ok")

    post("reset_game", {})
    print("SMOKE OK")


if __name__ == "__main__":
    main()
