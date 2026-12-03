import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_server_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("HSRGUI_USER_DATA", str(tmp_path))
    import importlib
    from hsrgui import paths
    importlib.reload(paths)
    from hsrgui import storage as storage_mod
    importlib.reload(storage_mod)
    from hsrgui import server
    importlib.reload(server)
    from fastapi.testclient import TestClient
    c = TestClient(server.app, base_url="http://127.0.0.1:8765")

    assert "elements" in c.get("/api/meta").json()
    assert c.get("/api/profiles").headers["cache-control"] == "no-store"
    assert c.get("/api/profiles", headers={"Host": "example.test"}).status_code == 400
    assert c.get("/api/profiles", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert c.get("/api/profiles", headers={"Origin": "http://127.0.0.1:9000"}).status_code == 403
    assert c.get("/api/profiles", headers={"Origin": str(c.base_url)}).json() == []
    ws = c.get("/api/workspace").json()
    assert ws["solvers"] and ws["problem"]["parties"]
    prev = c.post("/api/preview/party", json=ws["problem"]["parties"][0]).json()
    assert len(prev["members"]) == 4

    ws["solvers"][0]["max_battles"] = 800
    assert c.put("/api/workspace", json=ws).json()["ok"]
    run = c.post("/api/runs", json={"solver_id": ws["solvers"][0]["id"]}).json()
    rid = run["run_id"]
    assert rid == "R-0001"
    deadline = time.time() + 120
    while time.time() < deadline:
        r = c.get(f"/api/runs/{rid}").json()
        if r["status"] != "running":
            break
        time.sleep(0.5)
    assert r["status"] == "done", r.get("error")
    assert r["best_clear_av"] is not None
    assert r["result"]["routes"][0]["timeline"]
    lst = c.get("/api/runs").json()
    assert lst[0]["run_id"] == rid and lst[0]["best_clear_av"] == r["best_clear_av"]
    with c.stream("GET", f"/api/runs/{rid}/events") as s:
        body = "".join(s.iter_text())
    assert '"kind": "done"' in body
