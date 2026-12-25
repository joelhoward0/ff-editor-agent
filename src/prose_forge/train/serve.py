"""Serve the trained adapter as a small MCP server on this machine, for a tunnel to expose.

Separate from the hosted remote_server.py on purpose: that one has no login, and this one
spends this machine's GPU. Every request passes Gate before MCP sees any of it: the caller's
address must be one of Anthropic's (as reported by the tunnel; missing means refused), then
the bearer key must match. The addresses are shared by all Claude users, so the key is the
real lock. Delete the key file and restart to rotate it.

Each job is a `forge train write` subprocess: the GPU is freed when it exits, and polling
never blocks on generation. Jobs run one at a time, within a rolling daily word budget, and
their files are deleted after a day.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from starlette.responses import PlainTextResponse

KEY_PATH = Path(".serve-key")
JOBS = Path("drafts") / "remote"
MAX_CHARS = 100_000
MAX_WORDS = 5_000
DAILY_WORDS = 20_000
MIN_CHARGE = 700  # a section is up to ~700 words however few were asked for
KEEP_SECONDS = 24 * 3600
JOB_SECONDS = 3600
MAX_BODY = 512 * 1024
# https://platform.claude.com/docs/en/api/ip-addresses (outbound)
ANTHROPIC = [ipaddress.ip_network(n) for n in ("160.79.104.0/21", "153.61.208.0/20")]


def serve_key(path: Path = KEY_PATH) -> str:
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    key = path.read_text().strip()
    if len(key) < 32:
        raise ValueError(f"{path} is empty or too short; delete it to make a new key")
    return key


class Gate:
    """ASGI wrapper that refuses a request on its headers alone, before reading the body."""

    def __init__(self, app, key: str):
        self.app, self.expected = app, f"Bearer {key}".encode()

    def refusal(self, headers: list[tuple[bytes, bytes]]) -> int | None:
        # Tailscale sets X-Forwarded-For itself, replacing whatever the caller sent. Two
        # values, or none, mean the request did not come through it as expected.
        sources = [v for k, v in headers if k == b"x-forwarded-for"]
        try:
            [source] = sources
            address = ipaddress.ip_address(source.decode("ascii").strip())
        except ValueError:
            return 403
        if not any(address in net for net in ANTHROPIC):
            return 403
        keys = [v for k, v in headers if k == b"authorization"]
        if len(keys) != 1 or not hmac.compare_digest(keys[0], self.expected):
            return 401
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None  # no websockets here
        status = self.refusal(scope["headers"])
        if status:
            return await PlainTextResponse("", status)(scope, receive, send)
        return await self.app(scope, receive, send)


class Jobs:
    def __init__(self, run: str, root: Path = JOBS):
        self.run, self.root = run, root
        self.current: tuple[str, subprocess.Popen, float] | None = None
        self.lock = threading.Lock()  # tools run on worker threads

    def purge(self) -> None:
        """Delete job files over a day old, and stop a job that has run for an hour."""
        now = time.time()
        if self.current and now - self.current[2] > JOB_SECONDS:
            self.current[1].kill()  # does nothing if it already exited
        if self.root.exists():
            for f in self.root.iterdir():
                if f.is_file() and now - f.stat().st_mtime > KEEP_SECONDS:
                    f.unlink(missing_ok=True)

    def spent(self) -> int:
        """Words charged in the last day. The job records are the ledger, so a restart
        does not reset it."""
        return sum(max(MIN_CHARGE, json.loads(f.read_text())["words"])
                   for f in self.root.glob("*.json"))

    def start(self, text: str, words: int) -> dict:
        text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip()
        if len(text) > MAX_CHARS:
            return {"error": f"text is over {MAX_CHARS} characters; send the last few thousand"}
        if not 1 <= words <= MAX_WORDS:
            return {"error": f"words must be 1-{MAX_WORDS}"}
        with self.lock:
            self.purge()
            if self.current and self.current[1].poll() is None:
                return {"error": "busy", "job_id": self.current[0]}
            left = DAILY_WORDS - self.spent()
            if max(MIN_CHARGE, words) > left:
                return {"error": f"daily limit of {DAILY_WORDS} words: {max(0, left)} left"}
            job = secrets.token_hex(8)
            self.root.mkdir(parents=True, exist_ok=True)
            self.root.chmod(0o700)
            chapter = self.root / f"{job}.md"
            chapter.write_text(text, encoding="utf-8")
            chapter.with_suffix(".json").write_text(
                json.dumps({"words": words, "sent_chars": len(text)}))
            with chapter.with_suffix(".log").open("w") as log:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "prose_forge.cli", "train", "write", self.run,
                     str(chapter), "--words", str(words)],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            self.current = (job, proc, time.time())
        return {"job_id": job, "status": "running"}

    def get(self, job: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{16}", job):
            return {"error": "no such job"}
        with self.lock:
            self.purge()
            try:
                sent = json.loads((self.root / f"{job}.json").read_text())["sent_chars"]
                text = (self.root / f"{job}.md").read_text(encoding="utf-8")
            except FileNotFoundError:
                return {"error": "no such job"}
            status = "ended"  # an earlier job: the server no longer knows its exit code
            if self.current and self.current[0] == job:
                code = self.current[1].poll()
                status = "running" if code is None else "done" if code == 0 else "failed"
        return {"job_id": job, "status": status, "new_text": text[sent:].strip()}


def build(jobs: Jobs, key: str) -> Gate:
    mcp = MCPServer("voice-writer", instructions=(
        "Continues a chapter with a model trained on the author's own prose. Call "
        "start_writing, then get_writing about once a minute until status is not 'running'. "
        "The model only sees the last ~800 words and takes no instructions: steer it with "
        "the text you send. It knows no canon, so check continuity afterwards."))

    @mcp.tool()
    def start_writing(chapter_so_far: str, words: int = 600) -> dict:
        """Start continuing a chapter in the author's trained voice; returns a job_id.
        Send the chapter so far (the last ~1,000 words is enough)."""
        return jobs.start(chapter_so_far, words)

    @mcp.tool()
    def get_writing(job_id: str) -> dict:
        """A writing job's status and the new text so far (it grows a section at a time).
        Jobs are deleted after a day."""
        return jobs.get(job_id)

    # host here only sets Host-header checks, which a tunnel's hostname would fail; they
    # guard servers without a login against web pages, and Gate already does that.
    return Gate(mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0",
                                        max_request_body_size=MAX_BODY), key)


def serve(run: str, port: int) -> None:
    import uvicorn

    os.umask(0o077)  # drafts, logs and records: this user only
    jobs = Jobs(run)

    def hourly() -> None:
        while True:
            with jobs.lock:
                jobs.purge()
            time.sleep(3600)

    threading.Thread(target=hourly, daemon=True).start()
    uvicorn.run(build(jobs, serve_key()), host="127.0.0.1", port=port, access_log=False,
                proxy_headers=False, server_header=False, limit_concurrency=16)
