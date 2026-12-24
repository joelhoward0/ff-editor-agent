"""Serve the trained adapter as a small MCP server on this machine, for a tunnel to expose.

Separate from the hosted remote_server.py on purpose: that one has no login, and this one
spends this machine's GPU. The unguessable key in the URL path is the only credential, so
treat the URL like a password (delete the key file to rotate it).

Each job is a `forge train write` subprocess: the GPU is freed when it exits, and polling
never blocks on generation. Jobs run one at a time.
"""

from __future__ import annotations

import re
import secrets
import subprocess
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

KEY_PATH = Path(".serve-key")
JOBS = Path("drafts") / "remote"
MAX_CHARS = 400_000
MAX_WORDS = 5_000


def serve_key(path: Path = KEY_PATH) -> str:
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    key = path.read_text().strip()
    if len(key) < 32:
        raise ValueError(f"{path} is empty or too short; delete it to make a new key")
    return key


class Jobs:
    def __init__(self, run: str, root: Path = JOBS):
        self.run, self.root = run, root
        self.current: tuple[str, subprocess.Popen] | None = None

    def start(self, text: str, words: int) -> dict:
        if len(text) > MAX_CHARS:
            return {"error": f"text is over {MAX_CHARS} characters; send the last few thousand"}
        if not 1 <= words <= MAX_WORDS:
            return {"error": f"words must be 1-{MAX_WORDS}"}
        if self.current and self.current[1].poll() is None:
            return {"error": "busy", "job_id": self.current[0]}
        job = secrets.token_hex(8)
        self.root.mkdir(parents=True, exist_ok=True)
        chapter = self.root / f"{job}.md"
        chapter.write_text(text, encoding="utf-8")
        chapter.with_suffix(".start").write_text(text.rstrip(), encoding="utf-8")
        with chapter.with_suffix(".log").open("w") as log:
            proc = subprocess.Popen(
                [sys.executable, "-m", "prose_forge.cli", "train", "write", self.run,
                 str(chapter), "--words", str(words)],
                stdout=log, stderr=subprocess.STDOUT)
        self.current = (job, proc)
        return {"job_id": job, "status": "running"}

    def get(self, job: str) -> dict:
        start = self.root / f"{job}.start"
        if not re.fullmatch(r"[0-9a-f]{16}", job) or not start.exists():
            return {"error": "no such job"}
        before = start.read_text(encoding="utf-8")
        text = start.with_suffix(".md").read_text(encoding="utf-8")
        status = "ended"  # an earlier job: the server no longer knows its exit code
        if self.current and self.current[0] == job:
            code = self.current[1].poll()
            status = "running" if code is None else "done" if code == 0 else "failed"
        return {"job_id": job, "status": status, "new_text": text[len(before):].strip()}


def build(run: str, key: str, root: Path = JOBS):
    jobs = Jobs(run, root)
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
        """A writing job's status and the new text so far (it grows a section at a time)."""
        return jobs.get(job_id)

    # host here only sets Host-header checks, which a tunnel's hostname would fail.
    return mcp.streamable_http_app(streamable_http_path=f"/{key}/mcp", stateless_http=True,
                                   json_response=True, host="0.0.0.0")


def serve(run: str, port: int) -> None:
    import uvicorn

    # Loopback only; access logs would write the key to disk.
    uvicorn.run(build(run, serve_key()), host="127.0.0.1", port=port, access_log=False)
