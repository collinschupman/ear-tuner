import asyncio
import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable
from urllib.parse import urlparse

from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.settings import EarTunerSettings

logger = logging.getLogger(__name__)
WINDOW_READY_TIMEOUT_SECONDS = 30


def desktop_root() -> Path:
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[2]
    directory = Path(sys.executable).parent
    if sys.platform == "darwin":
        return directory.parent / "Resources"
    return directory


class DesktopPlugin(Protocol):
    async def restore(self) -> None: ...

    async def stop(self) -> bool: ...

    async def get_ear_tuner(self) -> EarTunerSettings: ...

    async def set_ear_tuner(self, value: dict[str, object]) -> bool: ...

    async def get_service_status(self) -> dict[str, bool]: ...


@runtime_checkable
class DesktopAudioControl(Protocol):
    async def set_audio_service(self, running: bool) -> bool: ...


@runtime_checkable
class DesktopOutputControl(Protocol):
    async def get_outputs(self) -> dict[str, object]: ...

    async def set_output(self, uid: str, expected: str) -> bool: ...


@runtime_checkable
class DesktopSpatialControl(Protocol):
    async def get_spatial_limiter(self) -> dict[str, bool]: ...

    async def set_spatial_limiter(self, enabled: bool, expected: bool) -> bool: ...


@runtime_checkable
class DesktopStatus(Protocol):
    async def audio_state(self) -> str: ...


async def _menu_action(
    plugin: DesktopPlugin, options: DesktopOptions, action: str
) -> dict[str, object]:
    if not isinstance(plugin, DesktopStatus):
        raise RuntimeError("Desktop audio status is unavailable")
    if action in ("enable", "bypass"):
        profile = await plugin.get_ear_tuner()
        enabled = action == "enable"
        if profile["enabled"] != enabled and not await plugin.set_ear_tuner(
            {**profile, "enabled": enabled, "expected": profile}
        ):
            raise RuntimeError("Audio settings were not confirmed")
    elif action in ("background-on", "background-off"):
        options.set_background(action == "background-on")
    elif action in ("login-on", "login-off"):
        options.set_login(action == "login-on")
    elif action != "status":
        raise ValueError("Unknown desktop command")
    return {
        "audio": await plugin.audio_state(),
        "background": options.background,
        "login": options.login,
        "canLogin": options.executable is not None,
    }


def run_desktop_server(
    script_directory: str,
    create_plugin: Callable[[], DesktopPlugin],
    host: str = "127.0.0.1",
    port: int = 5173,
    *,
    window_command: tuple[str, ...] = (),
    options: DesktopOptions | None = None,
) -> None:
    """Serve the standalone UI through the same plugin RPC lifecycle."""
    loop = asyncio.new_event_loop()
    worker = threading.Thread(target=loop.run_forever, name="ear-tuner-api")
    worker.start()
    try:
        _serve_desktop_server(
            script_directory, create_plugin, host, port, loop, window_command, options
        )
    finally:
        loop.call_soon_threadsafe(loop.stop)
        worker.join()
        loop.close()


def _serve_window(
    server: ThreadingHTTPServer,
    command: tuple[str, ...],
    ready: threading.Event,
    menu_token: str,
) -> int:
    server.timeout = 0.2
    with subprocess.Popen(
        [*command, "--port", str(server.server_port)],
        start_new_session=True,
        env={**os.environ, "EAR_TUNER_WINDOW_TOKEN": menu_token},
    ) as window:
        try:
            deadline = time.monotonic() + WINDOW_READY_TIMEOUT_SECONDS
            while (code := window.poll()) is None:
                if not ready.is_set() and time.monotonic() >= deadline:
                    raise RuntimeError("Desktop window timed out loading settings")
                server.handle_request()
            return code
        finally:
            if window.poll() is None:
                window.terminate()
                try:
                    window.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    window.kill()


def _serve_desktop_server(
    script_directory: str,
    create_plugin: Callable[[], DesktopPlugin],
    host: str,
    port: int,
    loop: asyncio.AbstractEventLoop,
    window_command: tuple[str, ...],
    options: DesktopOptions | None,
) -> None:
    web_root = os.path.join(script_directory, "dist-web")
    plugin = create_plugin()
    on_demand = getattr(plugin, "on_demand", False) is True
    window_ready = threading.Event()
    menu_token = secrets.token_urlsafe(32) if window_command and options else ""

    class DesktopHandler(SimpleHTTPRequestHandler):
        timeout = 5

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=web_root, **kwargs)

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def send_json(self, status: int, value: object) -> None:
            body = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def copyfile(self, source, outputfile) -> None:
            try:
                super().copyfile(source, outputfile)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self) -> None:
            request_path = urlparse(self.path).path
            if (
                request_path == "/api/spatial-limiter"
                and on_demand
                and isinstance(plugin, DesktopSpatialControl)
            ):
                state = asyncio.run_coroutine_threadsafe(
                    plugin.get_spatial_limiter(), loop
                ).result()
                self.send_json(200, state)
                return
            if request_path == "/api/windows-output" and isinstance(
                plugin, DesktopOutputControl
            ):
                try:
                    outputs = asyncio.run_coroutine_threadsafe(
                        plugin.get_outputs(), loop
                    ).result()
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    logger.error("Windows device discovery failed: %s", error)
                    self.send_json(
                        503, {"error": "Could not list Windows audio outputs"}
                    )
                    return
                self.send_json(200, outputs)
                return
            if request_path == "/api/ear-tuner":
                # A late response must not mark the replacement window ready.
                ready = window_ready
                self.send_json(
                    200,
                    asyncio.run_coroutine_threadsafe(
                        plugin.get_ear_tuner(), loop
                    ).result(),
                )
                ready.set()
                return
            if request_path == "/api/service-status":
                self.send_json(
                    200,
                    asyncio.run_coroutine_threadsafe(
                        plugin.get_service_status(), loop
                    ).result(),
                )
                return
            if (
                request_path == "/api/audio-service"
                and isinstance(plugin, DesktopStatus)
                and (
                    on_demand
                    or isinstance(plugin, (DesktopAudioControl, DesktopOutputControl))
                )
            ):
                state = asyncio.run_coroutine_threadsafe(
                    plugin.audio_state(), loop
                ).result()
                self.send_json(
                    200,
                    {
                        "running": state in ("enabled", "bypassed"),
                        "onDemand": on_demand,
                        "starting": state == "starting",
                        "startFailed": state == "start_failed",
                        "stereoUnavailable": state in ("waiting_stereo", "no_stereo"),
                        "reconnecting": state == "reconnecting",
                        "unavailable": state == "unavailable",
                        "windowsOutput": isinstance(plugin, DesktopOutputControl),
                    },
                )
                return
            if request_path == "/api/audio-service" and isinstance(
                plugin, DesktopAudioControl
            ):
                status = asyncio.run_coroutine_threadsafe(
                    plugin.get_service_status(), loop
                ).result()
                self.send_json(200, {"running": status["backend_running"]})
                return
            super().do_GET()

        def do_POST(self) -> None:
            request_path = urlparse(self.path).path
            menu = request_path == "/api/desktop-menu"
            output = request_path == "/api/windows-output"
            spatial = request_path == "/api/spatial-limiter"
            audio_control = request_path == "/api/audio-service" and isinstance(
                plugin, DesktopAudioControl
            )
            if menu:
                token = self.headers.get("X-Ear-Tuner-Window", "")
                if (
                    not menu_token
                    or not token.isascii()
                    or not secrets.compare_digest(menu_token, token)
                ):
                    self.send_error(403)
                    return
            elif output or spatial or on_demand:
                if output and not isinstance(plugin, DesktopOutputControl):
                    self.send_error(404)
                    return
                if spatial and not (
                    on_demand and isinstance(plugin, DesktopSpatialControl)
                ):
                    self.send_error(404)
                    return
                if on_demand and request_path not in (
                    "/api/ear-tuner",
                    "/api/spatial-limiter",
                ):
                    self.send_error(404)
                    return
                if (
                    self.headers.get("Origin")
                    != f"http://{host}:{self.server.server_address[1]}"
                ):
                    self.send_error(403)
                    return
            elif request_path != "/api/ear-tuner" and not audio_control:
                self.send_error(404)
                return
            try:
                if (
                    audio_control or menu or output or spatial or on_demand
                ) and self.headers.get_content_type() != "application/json":
                    raise ValueError("desktop commands require application/json")
                size = int(self.headers.get("Content-Length", "0"))
                if size <= 0 or size > 16 * 1024:
                    raise ValueError("invalid request size")
                value = json.loads(self.rfile.read(size))
                if not isinstance(value, dict):
                    raise ValueError("settings must be an object")
                if menu:
                    if (
                        options is None
                        or set(value) != {"action"}
                        or not isinstance(value["action"], str)
                    ):
                        raise ValueError("Expected a desktop action")
                    state = asyncio.run_coroutine_threadsafe(
                        _menu_action(plugin, options, value["action"]), loop
                    ).result()
                    self.send_json(200, state)
                    return
                if spatial and isinstance(plugin, DesktopSpatialControl):
                    if set(value) != {"enabled", "expected"} or not all(
                        isinstance(field, bool) for field in value.values()
                    ):
                        raise ValueError(
                            "Expected current and requested limiter states"
                        )
                    operation = plugin.set_spatial_limiter(
                        value["enabled"], value["expected"]
                    )
                elif output and isinstance(plugin, DesktopOutputControl):
                    if set(value) != {"uid", "expected"} or not all(
                        isinstance(field, str) and field for field in value.values()
                    ):
                        raise ValueError(
                            "Expected the selected and previous output IDs"
                        )
                    operation = plugin.set_output(value["uid"], value["expected"])
                elif audio_control and isinstance(plugin, DesktopAudioControl):
                    if set(value) != {"running"} or not isinstance(
                        value["running"], bool
                    ):
                        raise ValueError("running must be a boolean")
                    operation = plugin.set_audio_service(value["running"])
                else:
                    operation = plugin.set_ear_tuner(value)
                applied = asyncio.run_coroutine_threadsafe(operation, loop).result()
                self.send_json(200 if applied else 503, {"applied": applied})
            except TimeoutError:
                self.send_json(408, {"error": "request body timed out"})
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                self.send_json(400, {"error": str(exc)})
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                logger.error("Desktop command failed: %s", exc)
                self.send_json(503, {"error": "Desktop command could not be confirmed"})

    server = None
    startup = asyncio.run_coroutine_threadsafe(plugin.restore(), loop)
    try:
        startup.result()
        server = ThreadingHTTPServer((host, port), DesktopHandler)
        server.daemon_threads = False
        print(f"Ear Tuner desktop UI: http://{host}:{server.server_port}/", flush=True)
        if window_command:
            code = _serve_window(server, window_command, window_ready, menu_token)
            if code and window_ready.is_set() and "--smoke" not in window_command:
                logger.warning(
                    "Desktop window exited with code %d; reopening controls once", code
                )
                window_ready = threading.Event()
                if menu_token:
                    menu_token = secrets.token_urlsafe(32)
                code = _serve_window(server, window_command, window_ready, menu_token)
            if code:
                raise RuntimeError(f"Desktop window exited with code {code}")
        else:
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if not startup.done():
            startup.cancel()
        # Quit must interrupt an in-flight Mac permission wait before joining
        # the HTTP thread that requested it.
        shutdown = (
            asyncio.run_coroutine_threadsafe(plugin.stop(), loop) if on_demand else None
        )
        try:
            if server is not None:
                server.server_close()
        finally:
            if shutdown is None:
                shutdown = asyncio.run_coroutine_threadsafe(plugin.stop(), loop)
            stopped = shutdown.result()
            if not stopped:
                logger.error("Audio service did not confirm shutdown")
    if not stopped:
        raise RuntimeError("Could not stop desktop audio")
