"""Teste de ponta a ponta, só no Windows: instala, atualiza pelo mesmo caminho do botão e desfaz uma versão com defeito.

Usa pastas temporárias no lugar de %LOCALAPPDATA% e %APPDATA%.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
tmp = Path(tempfile.mkdtemp())
env = os.environ | {"LOCALAPPDATA": str(tmp / "local"), "APPDATA": str(tmp / "roaming"), "PYTHONUTF8": "1"}
(tmp / "roaming/Microsoft/Windows/Start Menu/Programs").mkdir(parents=True)
dest = tmp / "local/Programs/OpenProsa"
py = dest / "ambiente/Scripts/python.exe"


def version() -> str:
    return subprocess.run([py, "-c", "import openprosa;print(openprosa.__version__)"], cwd=dest, env=env,
                          capture_output=True, text=True, check=True).stdout.strip()


def new_version(number: str) -> Path:
    src = tmp / number
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "tests", "__pycache__"))
    (src / "openprosa/__init__.py").write_text(f'__version__ = "{number}"\n')
    return src


subprocess.run([sys.executable, "instalar.py", "--sem-abrir"], cwd=ROOT, env=env, check=True)
assert (tmp / "roaming/Microsoft/Windows/Start Menu/Programs/OpenProsa.lnk").exists(), "sem atalho"
first = version()
settings = tmp / "roaming/OpenProsa/settings.json"
settings.parent.mkdir(exist_ok=True)
settings.write_text('{"schema": 2, "beep": false}')
print("instalada:", first)

# O app aberto chama update.install e fecha alguns segundos depois; o instalador precisa esperar.
code = "import sys,time;from pathlib import Path;from openprosa import update;update.install(Path(sys.argv[1]));time.sleep(5)"
subprocess.run([py, "-c", code, str(new_version("99.0.0"))], cwd=dest, env=env, check=True)
log = tmp / "roaming/OpenProsa/app.log"
end = time.time() + 180
while time.time() < end and not (log.exists() and not (dest / "anterior").exists()):
    time.sleep(1)
end = time.time() + 240  # o app novo abre de verdade e baixa o modelo de voz
while time.time() < end and "pronto em" not in log.read_text("utf-8") and "ERROR" not in log.read_text("utf-8"):
    time.sleep(2)
running = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | % { \"$($_.ProcessId) $($_.CommandLine)\" }"],
                         capture_output=True, text=True).stdout
mine = [x.split()[0] for x in running.splitlines() if "OpenProsa.pyw" in x]
print("atualizada:", version(), "| app aberto:", bool(mine), "| registro:", log.read_text("utf-8") if log.exists() else "nenhum")
assert version() == "99.0.0" and mine, "a atualização não trocou a versão ou não abriu o app"
assert "modelo de voz small pronto" in log.read_text("utf-8"), "a voz não ficou pronta"
assert '"beep": false' in settings.read_text(), "os ajustes se perderam"
for pid in mine:
    subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True)

bad = new_version("100.0.0")
(bad / "requirements.txt").write_text("pacote-que-nao-existe-openprosa==1\n")
r = subprocess.run([py, "instalar.py", "--atualizar", "0", "--sem-abrir"], cwd=bad, env=env)
assert r.returncode == 1 and version() == "99.0.0" and (dest / "OpenProsa.pyw").exists(), "a versão anterior não voltou"
print("versão com defeito desfeita: ok")
