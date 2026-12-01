"""Start a temporary public HTTPS address for the local Cleaner project."""

import argparse
import os
import platform
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import urlopen

CLOUDFLARED = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-windows-amd64.exe"
)
PUBLIC_ADDRESS = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com\b")


def cloudflared(data_dir):
    installed = shutil.which("cloudflared")
    if installed:
        return Path(installed)
    binary = data_dir / "cloudflared.exe"
    if binary.is_file():
        return binary
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("Установи cloudflared для своей системы и добавь его в PATH.")
    print("Скачиваю cloudflared из официального релиза Cloudflare…", flush=True)
    temporary = None
    try:
        with urlopen(CLOUDFLARED, timeout=45) as response, NamedTemporaryFile(
            dir=data_dir, suffix=".download", delete=False
        ) as output:
            temporary = Path(output.name)
            if response.read(2) != b"MZ":
                raise RuntimeError("Cloudflare вернул файл, который не является Windows EXE.")
            output.write(b"MZ")
            shutil.copyfileobj(response, output)
        temporary.replace(binary)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return binary


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def read_tunnel(process, output, logfile):
    with logfile.open("a", encoding="utf-8") as log:
        for line in process.stdout:
            log.write(line)
            log.flush()
            match = PUBLIC_ADDRESS.search(line)
            if match:
                output.put(match.group())
    output.put(None)


def wait_for_health(url, process, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urlopen(url + "/health/ready", timeout=3) as response:
                if response.status == 200 and b'"status":"ok"' in response.read(200):
                    return True
        except (OSError, URLError):
            time.sleep(1)
    return False


def run(project):
    python = project / ".venv" / "Scripts" / "python.exe"
    if not python.is_file() or not (project / "backend/app/main.py").is_file():
        raise RuntimeError("Укажи путь к локальной папке Cleaner с установленной .venv.")
    if not (project / "frontend/dist/sw.js").is_file():
        raise RuntimeError("Сначала собери фронтенд Cleaner.")
    data = project / ".cleaner-data"
    data.mkdir(exist_ok=True)
    binary = cloudflared(data)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    local = f"http://127.0.0.1:{port}"

    logfile = data / "cloudflared.log"
    with ExitStack() as cleanup:
        tunnel = subprocess.Popen(
            [str(binary), "tunnel", "--url", local],
            cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
        cleanup.callback(stop, tunnel)
        addresses = queue.Queue()
        threading.Thread(
            target=read_tunnel, args=(tunnel, addresses, logfile), daemon=True,
        ).start()
        try:
            origin = addresses.get(timeout=60)
        except queue.Empty:
            origin = None
        if not origin:
            raise RuntimeError(f"Cloudflare не выдал адрес. Журнал: {logfile}")

        env = os.environ.copy()
        env["PUBLIC_ORIGIN"] = origin
        backend = subprocess.Popen(
            [str(python), "-m", "uvicorn", "backend.app.main:app",
             "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
            cwd=project, env=env,
        )
        cleanup.callback(stop, backend)
        if not wait_for_health(local, backend, 20):
            raise RuntimeError("Сервер Cleaner не прошел локальную проверку готовности.")

        print(f"\nОткрой на телефоне: {origin}/today", flush=True)
        if wait_for_health(origin, tunnel, 20):
            print("Публичный HTTPS-адрес отвечает.", flush=True)
        else:
            print("Не удалось подтвердить отклик с этого ПК. Проверь ссылку с телефона.", flush=True)
        print("Оставь это окно открытым. Ctrl+C завершит публикацию.", flush=True)
        while tunnel.poll() is None and backend.poll() is None:
            time.sleep(1)
        raise RuntimeError(f"Туннель или сервер завершился. Журнал: {logfile}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Путь к папке проекта Cleaner")
    try:
        run(parser.parse_args().project.resolve())
    except KeyboardInterrupt:
        print("\nПубликация остановлена.")
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))
