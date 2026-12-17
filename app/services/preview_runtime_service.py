import os
import socket
import subprocess
import sys
import time
from pathlib import Path


class PreviewRuntimeService:
    def __init__(self):
        self.process = None
        self._processes: dict[str, subprocess.Popen[bytes] | None] = {
            "dark": None,
            "light": None,
        }
        self.project_root = Path(__file__).resolve().parents[2]
        self.port = int(os.getenv("PREVIEW_PORT", "8501"))
        self.light_port = int(os.getenv("PREVIEW_LIGHT_PORT", "8502"))
        self.host = os.getenv("PREVIEW_HOST", "127.0.0.1")
        self.preview_app_path = (
            self.project_root / "app" / "services" / "renderers" / "preview_render.py"
        )

    def _port_for_theme(self, theme: str) -> int:
        return self.light_port if theme == "light" else self.port

    def is_running(self, theme: str | None = None) -> bool:
        if theme is not None:
            proc = self._processes.get(theme)
            return proc is not None and proc.poll() is None
        return any(
            proc is not None and proc.poll() is None
            for proc in self._processes.values()
        )

    def _start_theme(self, theme: str) -> None:
        if self.is_running(theme):
            return

        if not self.preview_app_path.exists():
            raise FileNotFoundError(f"{self.preview_app_path} not found")

        environment = os.environ.copy()
        environment.setdefault(
            "STREAMLIT_BUILDER_API_BASE",
            "http://localhost:8000",
        )

        port = self._port_for_theme(theme)
        theme_args = (
            [
                "--theme.base",
                "light",
                "--theme.primaryColor",
                "#f47721",
                "--theme.backgroundColor",
                "#f8fafc",
                "--theme.secondaryBackgroundColor",
                "#ffffff",
                "--theme.textColor",
                "#0f172a",
                "--theme.borderColor",
                "#dee2e6",
                "--theme.showWidgetBorder",
                "true",
            ]
            if theme == "light"
            else ["--theme.base", "dark"]
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(self.preview_app_path),
                "--server.port",
                str(port),
                "--server.address",
                self.host,
                "--server.headless",
                "true",
                "--server.enableCORS",
                "false",
                "--server.enableXsrfProtection",
                "false",
                "--server.fileWatcherType",
                "none",
                "--browser.gatherUsageStats",
                "false",
                *theme_args,
            ],
            cwd=str(self.project_root),
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=(
                subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            ),
        )
        self._processes[theme] = proc
        if theme == "dark":
            self.process = proc

    def _wait_until_listening(self, port: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((self.host, port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.1)

    def start(self) -> None:
        self._start_theme("dark")

    def ensure_started(self, theme: str = "dark") -> None:
        target = "light" if theme == "light" else "dark"
        was_running = self.is_running(target)
        self._start_theme(target)
        if not was_running:
            self._wait_until_listening(self._port_for_theme(target))

    def stop(self) -> None:
        seen: set[int] = set()
        candidates = [self.process, *self._processes.values()]
        for process in candidates:
            if process is None or id(process) in seen:
                continue
            seen.add(id(process))
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        self._processes = {"dark": None, "light": None}
        self.process = None


preview_runtime_service = PreviewRuntimeService()
