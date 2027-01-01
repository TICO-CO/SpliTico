"""Single local Forge 1.12.2 dedicated server for the duo instances."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen

from .config import DUO_SERVER_DIR, DUO_SERVER_PORT, PACK, WORK
from .install import duo_mods, install_mods, java8_path
from .util import read_text, write_text

FORGE_VERSION = PACK["forge"]
FORGE_INSTALLER = f"forge-1.12.2-{FORGE_VERSION}-installer.jar"
FORGE_INSTALLER_URL = (
    f"https://maven.minecraftforge.net/net/minecraftforge/forge/"
    f"1.12.2-{FORGE_VERSION}/{FORGE_INSTALLER}"
)
FORGE_SERVER_JAR = f"forge-1.12.2-{FORGE_VERSION}.jar"
PID_FILE = "mcsplit-server.pid"
CONSOLE_LOG = "mcsplit-console.log"


def server_dir() -> Path:
    return DUO_SERVER_DIR


def _download_forge_installer() -> Path:
    dest = WORK / FORGE_INSTALLER
    if dest.is_file() and dest.stat().st_size > 1000:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(FORGE_INSTALLER_URL, headers={"User-Agent": "Mozilla/5.0"})
    tmp = dest.with_name(dest.name + ".part")
    try:
        with urlopen(request, timeout=120) as response, tmp.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def _merge_server_properties(path: Path) -> None:
    preset = {
        "online-mode": "false",
        "server-ip": "127.0.0.1",
        "server-port": str(DUO_SERVER_PORT),
        "max-players": "2",
        "level-name": "world",
        "enable-rcon": "false",
    }
    lines = read_text(path).splitlines() if path.is_file() else []
    pending = dict(preset)
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0]
            if key in pending:
                output.append(f"{key}={pending.pop(key)}")
                continue
        output.append(line)
    if output and output[-1].strip():
        output.append("")
    output += [f"{key}={value}" for key, value in pending.items()]
    write_text(path, "\n".join(output) + "\n")


def install_server() -> Path:
    directory = server_dir()
    directory.mkdir(parents=True, exist_ok=True)
    java = java8_path()
    if java is None:
        raise RuntimeError("Java 8 not found; set JAVA8_HOME to a Java 8 install")
    forge_jar = directory / FORGE_SERVER_JAR
    if not forge_jar.is_file():
        installer = _download_forge_installer()
        print(f"installing Forge {FORGE_VERSION} server in {directory} ...")
        result = subprocess.run(
            [str(java), "-jar", str(installer), "--installServer"],
            cwd=directory,
            check=False,
        )
        if result.returncode != 0 or not forge_jar.is_file():
            raise RuntimeError(f"Forge server install failed (exit {result.returncode})")
    write_text(directory / "eula.txt", "eula=true\n")
    _merge_server_properties(directory / "server.properties")
    install_mods(directory / "mods", duo_mods())
    print(f"server ready: {directory}")
    return directory


def _pid_path(directory: Path) -> Path:
    return directory / PID_FILE


def server_pid() -> int | None:
    directory = server_dir()
    pid_file = _pid_path(directory)
    if not pid_file.is_file():
        return None
    try:
        pid = int(read_text(pid_file).strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        pid_file.unlink(missing_ok=True)
        return None
    return pid


def port_open(host: str = "127.0.0.1", port: int = DUO_SERVER_PORT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def start_server(wait_timeout: float = 180.0) -> int:
    pid = server_pid()
    if pid is not None:
        if port_open():
            print(f"server already running (pid {pid}, port {DUO_SERVER_PORT})")
            return pid
        raise RuntimeError(f"server process {pid} is running but port {DUO_SERVER_PORT} is not open")
    if port_open():
        raise RuntimeError(f"port {DUO_SERVER_PORT} is already in use by another process")
    directory = install_server()
    java = java8_path()
    if java is None:
        raise RuntimeError("Java 8 not found; set JAVA8_HOME to a Java 8 install")
    log_path = directory / CONSOLE_LOG
    log_handle = log_path.open("wb")
    command = [
        str(java),
        "-Xms512M",
        "-Xmx2G",
        "-jar",
        str(directory / FORGE_SERVER_JAR),
        "nogui",
    ]
    process = subprocess.Popen(
        command,
        cwd=directory,
        stdin=subprocess.DEVNULL,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log_handle.close()
    write_text(_pid_path(directory), f"{process.pid}\n")
    deadline = time.monotonic() + wait_timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _pid_path(directory).unlink(missing_ok=True)
            tail = ""
            if log_path.is_file():
                tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:])
            raise RuntimeError(f"server exited during startup:\n{tail}")
        if log_path.is_file():
            content = log_path.read_text(encoding="utf-8", errors="replace")
            if "Done (" in content and port_open():
                print(f"server running (pid {process.pid}, port {DUO_SERVER_PORT})")
                return process.pid
        time.sleep(0.5)
    stop_server()
    raise RuntimeError(f"server did not open port {DUO_SERVER_PORT} within {int(wait_timeout)}s")


def stop_server(timeout: float = 30.0) -> bool:
    directory = server_dir()
    pid = server_pid()
    if pid is None:
        print("server is not running")
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        _pid_path(directory).unlink(missing_ok=True)
        return True
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            _pid_path(directory).unlink(missing_ok=True)
            print("server stopped")
            return True
        time.sleep(0.5)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    _pid_path(directory).unlink(missing_ok=True)
    print("server killed after timeout")
    return True
