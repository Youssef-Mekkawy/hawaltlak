import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def no_real_chip(monkeypatch):
    """The tests enter many wrong PINs. They must never reach the security chip of the PC,
    because it would lock itself, also for Windows Hello."""
    from hawaltlak import chip
    monkeypatch.setattr(chip, "_load", lambda: None)
