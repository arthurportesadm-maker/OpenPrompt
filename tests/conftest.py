import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["OPENPROMPT_HOME"] = tempfile.mkdtemp()  # nunca toca nos dados de verdade
import pytest

@pytest.fixture(autouse=True)
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPROMPT_HOME", str(tmp_path))
    return tmp_path
