"""Instala (ou atualiza) o OpenProsa em %LOCALAPPDATA%\\Programs\\OpenProsa e cria os atalhos.

Pode ser rodado de novo sem problema: preferências, conta e histórico ficam em outra pasta (%APPDATA%).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "OpenProsa"
OLD_NAMES = {"WhisperArthur": "Whisper Arthur"}  # nome antigo da pasta -> nome antigo do atalho
SRC = Path(__file__).resolve().parent
ITEMS = ["openprosa", "OpenProsa.pyw", "requirements.txt", "icone.ico", "README.md"]


def shortcut(link: Path, target: Path, script: Path, icon: Path) -> None:
    """Cria um atalho .lnk pelo próprio Windows. Os caminhos vão por variáveis, para aceitar aspas e acentos."""
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:WA_LINK);$s.TargetPath=$env:WA_TARGET;"
          "$s.Arguments='\"'+$env:WA_SCRIPT+'\"';$s.WorkingDirectory=$env:WA_DIR;$s.IconLocation=$env:WA_ICON;$s.Save()")
    env = os.environ | {"WA_LINK": str(link), "WA_TARGET": str(target), "WA_SCRIPT": str(script),
                        "WA_DIR": str(script.parent), "WA_ICON": str(icon)}
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True)


def desktop() -> Path:
    """Área de trabalho de verdade (o OneDrive costuma mudar o lugar dela)."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        return Path(os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0]))


def adopt_old(base: Path, dest: Path) -> None:
    """Aproveita a instalação feita com o nome antigo, para não baixar os componentes de novo.

    Se o app antigo estiver aberto, o Windows recusa a troca (PermissionError) e nada muda.
    """
    for name in OLD_NAMES:
        old = base / name
        if not old.is_dir():
            continue
        if dest.exists():
            shutil.rmtree(old)
            continue
        old.rename(dest)
        shutil.rmtree(dest / "whisper_arthur", ignore_errors=True)
        (dest / f"{name}.pyw").unlink(missing_ok=True)


def move_autostart(command: str) -> None:
    """Se o app antigo abria junto com o Windows, o novo também abre, e o registro antigo sai."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                        winreg.KEY_READ | winreg.KEY_WRITE) as k:
        for name in OLD_NAMES:
            try:
                winreg.QueryValueEx(k, name)
            except FileNotFoundError:
                continue
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command)
            winreg.DeleteValue(k, name)


def wait_exit(pid: int, seconds: int = 60) -> None:
    """Espera o app fechar, porque o Windows não deixa trocar componentes em uso."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not h:  # já fechou
        return
    try:
        if k.WaitForSingleObject(h, seconds * 1000):
            raise PermissionError("o app não fechou")
    finally:
        k.CloseHandle(h)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def put_new(src: Path, dest: Path) -> None:
    """Guarda a versão instalada em "anterior" e copia a nova para o lugar dela."""
    old = dest / "anterior"
    _remove(old)
    old.mkdir()
    for name in ITEMS:
        if (dest / name).exists():
            (dest / name).rename(old / name)
        if (src / name).is_dir():
            shutil.copytree(src / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src / name, dest / name)


def put_back(dest: Path) -> bool:
    """Devolve a versão guardada em "anterior". False se não havia uma."""
    old = dest / "anterior"
    saved = list(old.iterdir()) if old.is_dir() else []
    for item in saved:
        _remove(dest / item.name)
        item.rename(dest / item.name)
    return bool(saved)


def main(update_pid: int | None = None, open_app: bool = True) -> int:
    base = Path(os.environ["LOCALAPPDATA"]) / "Programs"
    dest = base / NAME
    venv = dest / "ambiente"
    py, pyw = venv / "Scripts" / "python.exe", venv / "Scripts" / "pythonw.exe"
    if update_pid is not None:
        print("Atualizando o OpenProsa. Esta janela fecha sozinha no fim.")
        wait_exit(update_pid)
    print(f"Instalando em {dest}")
    adopt_old(base, dest)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        put_new(SRC, dest)
        prepare(venv, py, dest)
    except (OSError, subprocess.CalledProcessError):
        if put_back(dest):
            print("\nA versão nova não entrou. A anterior foi devolvida e continua funcionando.")
            if update_pid is not None and open_app:
                launch(pyw, dest)
        raise
    shutil.rmtree(dest / "anterior", ignore_errors=True)
    finish(dest, pyw)
    if open_app:
        print("\nPronto. Abrindo o OpenProsa. Da próxima vez, use o atalho na área de trabalho.")
        launch(pyw, dest)
    return 0


def launch(pyw: Path, dest: Path) -> None:
    subprocess.Popen([pyw, str(dest / f"{NAME}.pyw")], cwd=dest)


def prepare(venv: Path, py: Path, dest: Path) -> None:
    """Ambiente do Python e componentes."""
    if subprocess.run([py, "-c", ""]).returncode if py.exists() else True:
        print("Criando o ambiente do app...")
        shutil.rmtree(venv, ignore_errors=True)  # incompleto ou de um Python que não existe mais
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    print("Baixando os componentes (na primeira vez, alguns minutos)...")
    subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--progress-bar", "on",
                    "-r", str(dest / "requirements.txt")], check=True)
    print("Conferindo...")
    subprocess.run([py, "-c", "import faster_whisper, sounddevice, PySide6.QtWidgets, jwt, httpx, openprosa.ui.app"],
                   cwd=dest, check=True)


def finish(dest: Path, pyw: Path) -> None:
    """Atalhos e abertura junto com o Windows."""
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for folder in (desktop(), menu):
        try:
            shortcut(folder / "OpenProsa.lnk", pyw, dest / "OpenProsa.pyw", dest / "icone.ico")
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"Aviso: não consegui criar o atalho em {folder} ({e}).")
        for old in OLD_NAMES.values():
            (folder / f"{old}.lnk").unlink(missing_ok=True)
    try:
        move_autostart(f'"{pyw}" "{dest / "OpenProsa.pyw"}" --minimizado')
    except OSError as e:
        print(f"Aviso: não consegui atualizar a abertura junto com o Windows ({e}).")


if __name__ == "__main__":
    args = sys.argv[1:]
    updating = "--atualizar" in args
    try:
        sys.exit(main(int(args[args.index("--atualizar") + 1]) if updating else None, "--sem-abrir" not in args))
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"\nErro: {e}")
        if isinstance(e, PermissionError):
            print("Feche o app (ícone perto do relógio, botão direito, Sair) e tente de novo.")
        if updating and "--sem-abrir" not in args:
            input("Aperte Enter para fechar esta janela.")
        sys.exit(1)
