import hashlib, importlib.util, io, zipfile
from pathlib import Path
import httpx
import pytest
from openprompt import update


def _zip(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()

GOOD = _zip({"openprompt/instalar.py": "x", "openprompt/openprompt/__init__.py": ""})

def _github(monkeypatch, tag="v99.0.0", data=GOOD, status=200, **asset):
    a = {"name": update.ASSET, "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": "https://github.com/x/openprompt.zip"} | asset
    def handler(req):
        if req.url.host == "api.github.com":
            return httpx.Response(status, json={"tag_name": tag, "html_url": "https://github.com/x", "assets": [a]})
        return httpx.Response(200, content=data)
    monkeypatch.setattr(update, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))

def test_versions_compare_as_numbers():
    assert update.parse("v0.10.0") > update.parse("0.9.9")
    with pytest.raises(ValueError):
        update.parse("nova")

def test_finds_and_downloads(monkeypatch):
    _github(monkeypatch)
    rel, seen = update.check(), []
    assert rel.version == "99.0.0"
    assert (update.download(rel, seen.append) / "instalar.py").exists() and seen[-1] == 100

@pytest.mark.parametrize("kw", [{"tag": "v0.0.1"}, {"tag": "v" + update.__version__}, {"status": 404}])
def test_nothing_new(monkeypatch, kw):
    _github(monkeypatch, **kw)
    assert update.check() is None

@pytest.mark.parametrize("kw", [{"digest": None}, {"browser_download_url": "http://mau.com/a"}, {"name": "outro"},
                                {"tag": "x"}, {"status": 403}])
def test_bad_release_is_refused(monkeypatch, kw):
    _github(monkeypatch, **kw)
    with pytest.raises(update.UpdateError):
        update.check()

def test_tampered_or_incomplete_file_is_refused(monkeypatch):
    for kw in ({"digest": "sha256:" + "0" * 64}, {"data": b"nao e zip"}, {"data": _zip({"a.txt": "x"})}):
        _github(monkeypatch, **kw)
        with pytest.raises(update.UpdateError):
            update.download(update.check())

def test_installer_puts_the_old_version_back(tmp_path):
    spec = importlib.util.spec_from_file_location("instalar", Path(__file__).parents[1] / "instalar.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    src, dest = tmp_path / "src", tmp_path / "dest"
    for d, v in ((src, "nova"), (dest, "velha")):
        (d / "openprompt").mkdir(parents=True); (d / "openprompt/v").write_text(v)
        for f in m.ITEMS[1:]:
            (d / f).write_text(v)
    m.put_new(src, dest)
    assert (dest / "openprompt/v").read_text() == (dest / "OpenPrompt.pyw").read_text() == "nova"
    assert m.put_back(dest) and {(dest / f).read_text() for f in m.ITEMS[1:]} == {"velha"}
    assert (dest / "openprompt/v").read_text() == "velha"
    (src / "OpenPrompt.pyw").unlink()              # falha no meio da cópia
    with pytest.raises(OSError):
        m.put_new(src, dest)
    assert m.put_back(dest) and (dest / "openprompt/v").read_text() == (dest / "OpenPrompt.pyw").read_text() == "velha"
