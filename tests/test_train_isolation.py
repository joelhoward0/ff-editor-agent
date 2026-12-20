"""The servers must never import the training subpackage (or torch)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_servers_do_not_import_train():
    code = (
        "import sys; sys.path.insert(0, '.'); import mcp_server, remote_server; "
        "bad = sorted(m for m in sys.modules "
        "if m.startswith('prose_forge.train') or m.split('.')[0] in "
        "('torch', 'transformers', 'peft', 'bitsandbytes', 'datasets')); "
        "print(','.join(bad))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "", f"servers pulled in: {out.stdout.strip()}"
