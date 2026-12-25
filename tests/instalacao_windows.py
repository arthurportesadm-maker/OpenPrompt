"""Teste de ponta a ponta, só no Windows, pelos mesmos caminhos do botão "Atualizar agora".

1. Instala a 0.8.1 publicada, do tempo em que o app se chamava OpenProsa.
2. Tenta uma versão com defeito: a 0.8.1 precisa voltar, no lugar de antes, e abrir.
3. Atualiza para esta versão: nome, pastas, ajustes, modelos, atalhos e abertura com o Windows precisam acompanhar.
4. Atualiza mais uma vez, já com o nome novo, e desfaz outra versão com defeito.

Usa pastas temporárias no lugar de %LOCALAPPDATA% e %APPDATA%, mas mexe na área de trabalho e no registro do usuário.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import winreg
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_ZIP = "https://github.com/arthurportesadm-maker/openprompt/releases/download/v0.8.1/openprosa.zip"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
tmp = Path(tempfile.mkdtemp()).resolve()
local, roaming = tmp / "local", tmp / "roaming"
env = os.environ | {"LOCALAPPDATA": str(local), "APPDATA": str(roaming), "PYTHONUTF8": "1"}
menu = roaming / "Microsoft/Windows/Start Menu/Programs"
menu.mkdir(parents=True)
old, new = local / "Programs/OpenProsa", local / "Programs/OpenPrompt"
started = time.time()


def say(*a) -> None:
    print(f"[{time.time() - started:.0f}s]", *a, flush=True)


def version(home: Path) -> str:
    code = f"import {home.name.lower()} as p;print(p.__version__)"
    return subprocess.run([home / "ambiente/Scripts/python.exe", "-c", code], cwd=home, env=env,
                          capture_output=True, text=True, check=True).stdout.strip()


def make(number: str, broken: bool = False) -> Path:
    src = tmp / number
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "tests", "__pycache__"))
    (src / "openprompt/__init__.py").write_text(f'__version__ = "{number}"\n')
    if broken:
        (src / "requirements.txt").write_text("pacote-que-nao-existe-openprompt==1\n")
    return src


def press_update(home: Path, src: Path) -> None:
    """O que o app aberto faz: põe a versão nova na pasta de dados, chama update.install e fecha segundos depois."""
    data = roaming / home.name / "atualizacao/novo"
    shutil.rmtree(data, ignore_errors=True)
    shutil.copytree(src, data / "app")
    code = (f"import sys,time;from pathlib import Path;from {home.name.lower()} import update;"
            "update.install(Path(sys.argv[1]));time.sleep(3)")
    subprocess.run([home / "ambiente/Scripts/python.exe", "-c", code, str(data / "app")], cwd=home, env=env, check=True)


def processes() -> list[tuple[str, str]]:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                          "% { \"$($_.ProcessId) $($_.CommandLine)\" }"], capture_output=True, text=True).stdout
    return [tuple(x.split(" ", 1)) for x in out.splitlines() if " " in x]


def wait_open(script: str, seconds: int = 180) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if any(script in cmd and "instalar.py" not in cmd for _, cmd in processes()):
            return
        time.sleep(1)
    raise AssertionError(f"{script} não abriu. Pastas: {[str(p) for p in local.glob('Programs/*')]}, {processes()}")


def close_all() -> None:
    for pid, cmd in processes():
        if any(x in cmd for x in ("OpenProsa.pyw", "OpenPrompt.pyw", "instalar.py")):
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True)
    time.sleep(2)


def autostart(name: str) -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


# 1. a versão antiga, com ajustes, um modelo e abertura junto com o Windows
urllib.request.urlretrieve(OLD_ZIP, tmp / "antiga.zip")
zipfile.ZipFile(tmp / "antiga.zip").extractall(tmp / "antiga")
subprocess.run([sys.executable, "instalar.py", "--sem-abrir"], cwd=tmp / "antiga/openprosa", env=env, check=True)
assert version(old) == "0.8.1" and (menu / "OpenProsa.lnk").exists()
(roaming / "OpenProsa").mkdir(exist_ok=True)
(roaming / "OpenProsa/settings.json").write_text('{"schema": 2, "beep": false}')
(local / "OpenProsa/modelos").mkdir(parents=True)
(local / "OpenProsa/modelos/marca.txt").write_text("x")
pins = roaming / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
pins.mkdir(parents=True)
shutil.copy(menu / "OpenProsa.lnk", pins)
with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
    winreg.SetValueEx(key, "OpenProsa", 0, winreg.REG_SZ, "antigo")
say("0.8.1 instalada")

# 2. versão com defeito: volta tudo
press_update(old, make("50.0.0", broken=True))
time.sleep(5)
wait_open("OpenProsa.pyw")
assert version(old) == "0.8.1" and (old / "OpenProsa.pyw").exists() and not new.exists(), "a 0.8.1 não voltou"
assert (menu / "OpenProsa.lnk").exists() and autostart("OpenProsa") == "antigo"
say("versão com defeito desfeita, 0.8.1 aberta")
close_all()

# 3. a troca de nome
press_update(old, make("60.0.0"))
wait_open("OpenPrompt.pyw")
log = roaming / "OpenPrompt/app.log"
end = time.time() + 240
while time.time() < end and not (log.exists() and ("pronto em" in log.read_text("utf-8") or "ERROR" in log.read_text("utf-8"))):
    time.sleep(2)
say("registro:", log.read_text("utf-8") if log.exists() else [str(p) for p in roaming.iterdir()])
assert "modelo de voz small pronto" in log.read_text("utf-8"), "a voz não ficou pronta"
assert version(new) == "60.0.0" and not old.exists(), "a pasta do programa não trocou de nome"
assert not (roaming / "OpenProsa").exists() and not (local / "OpenProsa").exists(), "sobrou pasta de dados antiga"
assert '"beep": false' in (roaming / "OpenPrompt/settings.json").read_text(), "os ajustes se perderam"
assert (local / "OpenPrompt/modelos/marca.txt").exists(), "os modelos se perderam"
assert (menu / "OpenPrompt.lnk").exists() and not (menu / "OpenProsa.lnk").exists(), "atalho errado"
assert b"O\0p\0e\0n\0P\0r\0o\0m\0p\0t\0" in (pins / "OpenProsa.lnk").read_bytes(), "ícone fixado aponta para o app antigo"
assert autostart("OpenProsa") is None and "OpenPrompt.pyw" in autostart("OpenPrompt"), "abertura com o Windows errada"
assert not (new / "openprosa").exists() and not (new / "anterior").exists()
say("0.8.1 virou OpenPrompt")
close_all()

# 4. atualizações seguintes, já com o nome novo
press_update(new, make("99.0.0"))
time.sleep(5)
wait_open("OpenPrompt.pyw")
assert version(new) == "99.0.0"
close_all()
bad = make("100.0.0", broken=True)
r = subprocess.run([new / "ambiente/Scripts/python.exe", "instalar.py", "--atualizar", "0", "--sem-abrir"], cwd=bad, env=env)
assert r.returncode == 1 and version(new) == "99.0.0" and (new / "OpenPrompt.pyw").exists(), "a versão anterior não voltou"
with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_WRITE) as key:
    winreg.DeleteValue(key, "OpenPrompt")
say("tudo certo")
