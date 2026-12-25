"""Instala (ou atualiza) o OpenPrompt em %LOCALAPPDATA%\\Programs\\OpenPrompt e cria os atalhos.

Pode ser rodado de novo sem problema: preferências, conta e histórico ficam em outra pasta (%APPDATA%).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

NAME = "OpenPrompt"
OLD_NAMES = {"OpenProsa": "OpenProsa", "WhisperArthur": "Whisper Arthur"}  # nome antigo da pasta -> do atalho
OLD_ITEMS = ["openprosa", "OpenProsa.pyw", "whisper_arthur", "WhisperArthur.pyw"]
SRC = Path(__file__).resolve().parent
ITEMS = ["openprompt", "OpenPrompt.pyw", "requirements.txt", "icone.ico", "README.md"]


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


def adopt_old(base: Path, dest: Path) -> Path | None:
    """Aproveita a instalação feita com um nome antigo, para não baixar os componentes de novo.

    Devolve a pasta antiga, para poder voltar a ela se algo falhar. Se o app antigo estiver aberto, o Windows
    recusa a troca (PermissionError) e nada muda.
    """
    if dest.exists():
        return None
    for name in OLD_NAMES:
        if (base / name).is_dir():
            move(base / name, dest)
            return base / name
    return None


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


def move(src: Path, dest: Path, tries: int = 12) -> None:
    """Renomeia. Insiste por alguns segundos: um programa que acabou de fechar ou o antivírus pode segurar a pasta."""
    for n in range(tries):
        try:
            src.rename(dest)
            return
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(0.5)


def leave_old_folder(base: Path, pid: int, rest: list[str]) -> bool:
    """Na troca de nome, este instalador roda com o Python que está dentro da pasta a renomear, e o Windows recusa.

    Nesse caso, passa o trabalho para o Python do sistema, na mesma janela, e devolve True para este sair.
    """
    here = Path(sys.prefix).parent
    if sys.prefix == sys.base_prefix or not any((base / n).is_dir() and here.samefile(base / n) for n in OLD_NAMES):
        return False
    pids = ",".join(map(str, (pid, os.getpid(), os.getppid())))  # o app, este processo e o python.exe do ambiente
    subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-X", "utf8", str(Path(__file__).resolve()),
                      "--atualizar", pids, *rest], cwd=base)
    return True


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
    for name in ITEMS + OLD_ITEMS:
        if (dest / name).exists():
            move(dest / name, old / name)
    for name in ITEMS:
        if (src / name).is_dir():
            shutil.copytree(src / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src / name, dest / name)


def put_back(dest: Path, home: Path | None = None) -> Path | None:
    """Devolve a versão guardada em "anterior" e, se o nome mudou, a pasta antiga (`home`).

    Devolve o arquivo que abre essa versão, ou None se não havia uma.
    """
    old = dest / "anterior"
    saved = list(old.iterdir()) if old.is_dir() else []
    for item in saved:
        _remove(dest / item.name)
        move(item, dest / item.name)
    if home:
        for name in (NAME.lower(), f"{NAME}.pyw"):
            _remove(dest / name)
        move(dest, home)
        return home / f"{home.name}.pyw"
    return dest / f"{NAME}.pyw" if saved else None


def main(update_pids: list[int] | None = None, open_app: bool = True) -> int:
    base = Path(os.environ["LOCALAPPDATA"]) / "Programs"
    dest = base / NAME
    venv = dest / "ambiente"
    py, pyw = venv / "Scripts" / "python.exe", venv / "Scripts" / "pythonw.exe"
    if update_pids is not None:
        if leave_old_folder(base, update_pids[0], [] if open_app else ["--sem-abrir"]):
            return 0
        print(f"Atualizando para o {NAME}. Esta janela fecha sozinha no fim.")
        for pid in update_pids:
            wait_exit(pid)
    print(f"Instalando em {dest}")
    home = adopt_old(base, dest)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        put_new(SRC, dest)
        prepare(venv, py, dest)
    except (OSError, subprocess.CalledProcessError):
        back = put_back(dest, home)
        if back:
            print("\nA versão nova não entrou. A anterior foi devolvida e continua funcionando.")
            if update_pids is not None and open_app:
                launch(back)
        raise
    shutil.rmtree(dest / "anterior", ignore_errors=True)
    finish(dest, pyw)
    for name in OLD_NAMES:  # sobra de uma instalação antiga que não foi aproveitada
        shutil.rmtree(base / name, ignore_errors=True)
    if open_app:
        print(f"\nPronto. Abrindo o {NAME}. Da próxima vez, use o atalho na área de trabalho.")
        launch(dest / f"{NAME}.pyw")
    return 0


def launch(script: Path) -> None:
    subprocess.Popen([script.parent / "ambiente" / "Scripts" / "pythonw.exe", str(script)], cwd=script.parent)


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
    subprocess.run([py, "-c", "import faster_whisper, sounddevice, PySide6.QtWidgets, jwt, httpx, openprompt.ui.app"],
                   cwd=dest, check=True)


def finish(dest: Path, pyw: Path) -> None:
    """Atalhos e abertura junto com o Windows."""
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for folder in (desktop(), menu):
        try:
            shortcut(folder / "OpenPrompt.lnk", pyw, dest / "OpenPrompt.pyw", dest / "icone.ico")
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"Aviso: não consegui criar o atalho em {folder} ({e}).")
        for old in OLD_NAMES.values():
            (folder / f"{old}.lnk").unlink(missing_ok=True)
    pins = Path(os.environ["APPDATA"], "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar")
    for old in OLD_NAMES.values():  # ícone fixado na barra de tarefas: passa a abrir o app novo
        if (pins / f"{old}.lnk").exists():
            try:
                shortcut(pins / f"{old}.lnk", pyw, dest / f"{NAME}.pyw", dest / "icone.ico")
            except (OSError, subprocess.CalledProcessError) as e:
                print(f"Aviso: não consegui ajustar o ícone da barra de tarefas ({e}).")
    try:
        move_autostart(f'"{pyw}" "{dest / "OpenPrompt.pyw"}" --minimizado')
    except FileNotFoundError:  # nenhum programa abre junto com o Windows
        pass
    except OSError as e:
        print(f"Aviso: não consegui atualizar a abertura junto com o Windows ({e}).")


if __name__ == "__main__":
    args = sys.argv[1:]
    updating = "--atualizar" in args
    try:
        sys.exit(main([int(x) for x in args[args.index("--atualizar") + 1].split(",")] if updating else None,
                      "--sem-abrir" not in args))
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"\nErro: {e}")
        if isinstance(e, PermissionError):
            print("Feche o app (ícone perto do relógio, botão direito, Sair) e tente de novo.")
        if updating and "--sem-abrir" not in args:
            input("Aperte Enter para fechar esta janela.")
        sys.exit(1)
