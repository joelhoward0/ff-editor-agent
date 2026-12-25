"""GPU check: skipped unless the train group is installed and CUDA is visible."""

import pytest

torch = pytest.importorskip("torch")
pytestmark = pytest.mark.skipif(not torch.cuda.is_available(), reason="no CUDA GPU")


def test_report_sees_gpu():
    from prose_forge.train.env import report

    info = report()
    assert info["cuda"] and info["vram_gb"] > 0
