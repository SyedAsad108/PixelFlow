from dataclasses import fields

import pytest

from worker.config import ImageConfig


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    """User overrides must not change the expected defaults, even in subprocesses."""
    for field in fields(ImageConfig):
        monkeypatch.delenv(field.name.upper(), raising=False)
