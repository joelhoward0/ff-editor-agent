"""The desktop endpoint: only the keyed path answers, and one job runs at a time."""

import sys

from starlette.testclient import TestClient

from prose_forge.train import serve

HEADERS = {"Accept": "application/json, text/event-stream"}
CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


def test_only_the_keyed_path_answers(tmp_path):
    key = serve.serve_key(tmp_path / "k")
    assert key == serve.serve_key(tmp_path / "k")  # stable across restarts
    assert (tmp_path / "k").stat().st_mode & 0o077 == 0
    with TestClient(serve.build("run.yaml", key, tmp_path)) as client:
        for path in ("/mcp", "/wrong/mcp", "/"):
            assert client.post(path, json=CALL, headers=HEADERS).status_code == 404
        r = client.post(f"/{key}/mcp", json=CALL, headers=HEADERS)
        assert {t["name"] for t in r.json()["result"]["tools"]} == {"start_writing", "get_writing"}


def test_jobs(tmp_path, monkeypatch):
    real = serve.subprocess.Popen
    script = "import sys; open(sys.argv[1], 'a').write('\\n\\nnew bit\\n'); sys.stdin.read()"
    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: real(
        [sys.executable, "-c", script, cmd[6]], stdin=serve.subprocess.PIPE, **kw))
    jobs = serve.Jobs("run.yaml", tmp_path)
    assert "error" in jobs.start("x", 0)
    job = jobs.start("He waits.\n", 50)["job_id"]
    assert jobs.get(job)["status"] == "running"
    assert jobs.start("again", 50) == {"error": "busy", "job_id": job}
    jobs.current[1].communicate()
    assert jobs.get(job) == {"job_id": job, "status": "done", "new_text": "new bit"}
    assert "error" in jobs.get("../../etc/passwd")
