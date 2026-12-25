"""The desktop endpoint: who gets in, what a job may spend, and how long it is kept."""

import os
import sys
import time

import pytest
from starlette.testclient import TestClient

from prose_forge.train import serve

KEY = "k" * 43
CLAUDE = "160.79.104.10"
CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


def test_key_file_is_private_and_stable(tmp_path):
    key = serve.serve_key(tmp_path / "k")
    assert key == serve.serve_key(tmp_path / "k") and len(key) >= 43
    assert (tmp_path / "k").stat().st_mode & 0o077 == 0
    (tmp_path / "k").write_text("")
    with pytest.raises(ValueError):
        serve.serve_key(tmp_path / "k")


def test_gate(tmp_path):
    accept = ("Accept", "application/json, text/event-stream")
    ip, auth = ("X-Forwarded-For", CLAUDE), ("Authorization", f"Bearer {KEY}")
    refused = [
        ([], 403),
        ([auth], 403),  # right key, but not through the tunnel
        ([auth, ("X-Forwarded-For", "8.8.8.8")], 403),
        ([auth, ("X-Forwarded-For", "127.0.0.1")], 403),
        ([auth, ("X-Forwarded-For", f"{CLAUDE}, 8.8.8.8")], 403),
        ([auth, ip, ("X-Forwarded-For", "8.8.8.8")], 403),
        ([auth, ("X-Forwarded-For", "nonsense")], 403),
        ([ip], 401),
        ([ip, ("Authorization", "Bearer wrong")], 401),
        ([ip, ("Authorization", "Bearer ")], 401),
        ([ip, ("Authorization", KEY)], 401),
        ([ip, ("Authorization", b"Bearer \xff\xfe")], 401),
        ([ip, auth, auth], 401),
    ]
    with TestClient(serve.build(serve.Jobs("run.yaml", tmp_path), KEY)) as client:
        for headers, status in refused:
            for method in ("GET", "POST", "DELETE", "OPTIONS"):
                r = client.request(method, "/mcp", json=CALL, headers=[accept, *headers])
                assert (r.status_code, r.text) == (status, ""), (method, headers)
        # The key is not accepted anywhere in the URL.
        for url in (f"/{KEY}/mcp", f"/mcp?key={KEY}"):
            assert client.post(url, json=CALL, headers=[accept, ip]).status_code == 401
        r = client.post("/mcp", json=CALL, headers=[accept, ip, auth])
        assert {t["name"] for t in r.json()["result"]["tools"]} == {"start_writing", "get_writing"}
        big = {**CALL, "params": {"x": "a" * serve.MAX_BODY}}
        assert client.post("/mcp", json=big, headers=[accept, ip, auth]).status_code == 413


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    """Jobs whose subprocess appends "new bit", then runs until its stdin closes."""
    real = serve.subprocess.Popen
    script = "import sys; open(sys.argv[1], 'a').write('\\n\\nnew bit\\n'); sys.stdin.read()"
    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: real(
        [sys.executable, "-c", script, cmd[6]], **{**kw, "stdin": serve.subprocess.PIPE}))
    jobs = serve.Jobs("run.yaml", tmp_path / "remote")
    yield jobs
    if jobs.current:
        jobs.current[1].kill()


def finish(jobs):
    jobs.current[1].communicate()


def test_one_job_at_a_time(jobs):
    assert "error" in jobs.start("x", 0)
    assert "error" in jobs.start("x", serve.MAX_WORDS + 1)
    assert "error" in jobs.start("x" * (serve.MAX_CHARS + 1), 50)
    job = jobs.start("He waits.\r\nStill.\r\n", 50)["job_id"]
    assert jobs.get(job)["status"] == "running"
    assert jobs.start("again", 50) == {"error": "busy", "job_id": job}
    finish(jobs)
    assert jobs.get(job) == {"job_id": job, "status": "done", "new_text": "new bit"}
    for bad in ("../../etc/passwd", "0" * 16, job + "\n", ""):
        assert jobs.get(bad) == {"error": "no such job"}


def test_daily_budget_survives_a_restart(jobs, monkeypatch):
    monkeypatch.setattr(serve, "DAILY_WORDS", 1500)
    for _ in range(2):  # each 1-word request is charged a whole section
        assert "job_id" in jobs.start("x", 1)
        finish(jobs)
    assert "daily limit" in jobs.start("x", 1)["error"]
    assert "daily limit" in serve.Jobs("run.yaml", jobs.root).start("x", 1)["error"]


def test_old_jobs_are_deleted_and_stuck_ones_stopped(jobs):
    job = jobs.start("secret prose", 50)["job_id"]
    jobs.current = (*jobs.current[:2], time.time() - serve.JOB_SECONDS - 1)
    jobs.purge()
    assert jobs.current[1].wait(10) != 0
    assert jobs.get(job)["status"] == "failed"
    for f in jobs.root.iterdir():
        os.utime(f, (0, time.time() - serve.KEEP_SECONDS - 1))
    assert jobs.get(job) == {"error": "no such job"}
    assert list(jobs.root.iterdir()) == []
