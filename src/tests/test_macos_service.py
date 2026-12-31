import asyncio
import http.client
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from ear_tuner import macos_desktop, macos_service
from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import _menu_action
from ear_tuner.macos_desktop import MacOSDesktopPlugin
from ear_tuner.macos_service import MacOSAudioService, MacOSBackendClient
from ear_tuner.settings import DEFAULT_EAR_TUNER, SettingsManager
from tests import macos_smoke

NATIVE_HELPER = r"""
import argparse
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int)
parser.add_argument("--port-file")
parser.add_argument("--mode-file")
parser.add_argument("--record-file")
parser.add_argument("--session")
parser.add_argument("--watch-host", action="store_true")
parser.add_argument("--ignore-term", action="store_true")
args = parser.parse_args()
output = Path(args.mode_file).read_text()
if args.ignore_term:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
else:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        mode = Path(args.mode_file).read_text()
        if mode == "mono":
            sys.exit(2)
        if mode == "denied":
            sys.exit(1)
        if self.path.startswith("/api/v1/diagnostics"):
            body = json.dumps({
                "platform": "coreaudio",
                "session": "foreign-session" if mode == "foreign" else args.session,
                "pid": os.getpid(),
                "output_uid": "bluetooth" if output == "bluetooth" else "current-default-output",
                "audio_ready": mode != "not-ready",
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body) + (10 if mode == "truncated" else 0)))
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True
        elif self.path.startswith("/api/v1/control"):
            record = Path(args.record_file)
            temporary = record.with_suffix(".tmp")
            temporary.write_text(json.dumps(parse_qs(urlparse(self.path).query)))
            temporary.replace(record)
            if mode == "bad-control":
                self.wfile.write(b"NOT HTTP\r\n\r\n")
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")
        else:
            self.send_error(404)

HTTPServer.allow_reuse_address = True
server = HTTPServer(("127.0.0.1", args.port), Handler)
port = Path(args.port_file)
temporary = port.with_suffix(".tmp")
temporary.write_text(str(server.server_address[1]))
temporary.replace(port)
server.serve_forever()
"""


class MacOSLauncherTests(unittest.TestCase):
    def test_native_window_uses_comparison_builds_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = tuple(
                root / "native" / "build-current" / name / "ear_tuner_macos"
                for name in ("compare-standard", "compare-spatial64")
            )
            for path in (
                *paths,
                root / "dist-web" / "index.html",
                root / "tmp/gui/desktop",
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with (
                patch.object(macos_desktop.sys, "platform", "darwin"),
                patch.object(macos_desktop, "desktop_root", return_value=root),
                patch.object(Path, "home", return_value=root),
                patch.object(macos_desktop, "run_desktop_server") as server,
                patch.object(macos_desktop.logging, "basicConfig"),
                patch.object(macos_desktop.logging, "FileHandler"),
            ):
                for arguments, expected in (
                    (["ear-tuner", "--native-window"], paths[0]),
                    (
                        [
                            "ear-tuner",
                            "--native-window",
                            "--native-backend",
                            str(paths[1]),
                        ],
                        paths[1],
                    ),
                ):
                    with patch.object(sys, "argv", arguments):
                        self.assertEqual(macos_desktop.main(), 0)
                    plugin = server.call_args.args[1]()
                    self.assertEqual(plugin._mac_audio.executable, expected)
                    self.assertEqual(plugin._spatial_backends, paths)

    def test_selected_backend_is_used_for_devices_and_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = (root / "alternate-backend").resolve()
            backend.touch()
            (root / "dist-web").mkdir()
            (root / "dist-web" / "index.html").touch()
            with (
                patch.object(macos_desktop.sys, "platform", "darwin"),
                patch.object(macos_desktop, "desktop_root", return_value=root),
                patch.object(Path, "home", return_value=root),
                patch.object(macos_desktop.subprocess, "run") as run,
                patch.object(macos_desktop, "run_desktop_server") as server,
                patch.object(macos_desktop.logging, "basicConfig"),
                patch.object(macos_desktop.logging, "FileHandler"),
            ):
                run.return_value.returncode = 0
                with patch.object(
                    sys,
                    "argv",
                    ["ear-tuner", "--native-backend", str(backend), "--list-devices"],
                ):
                    self.assertEqual(macos_desktop.main(), 0)
                run.assert_called_once_with(
                    [str(backend), "--list-devices"], check=False
                )
                with patch.object(
                    sys, "argv", ["ear-tuner", "--native-backend", str(backend)]
                ):
                    self.assertEqual(macos_desktop.main(), 0)
                plugin = server.call_args.args[1]()
                self.assertEqual(plugin._mac_audio.executable, backend)

    def test_selected_backend_must_exist(self):
        with (
            patch.object(macos_desktop.sys, "platform", "darwin"),
            patch.object(
                sys, "argv", ["ear-tuner", "--native-backend", "/missing/backend"]
            ),
            self.assertRaises(SystemExit) as result,
        ):
            macos_desktop.main()
        self.assertEqual(result.exception.code, 2)


class MacOSServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.logger = Mock()
        self.service = MacOSAudioService(
            Path("/native/ear_tuner_macos"),
            Path(self.temporary.name) / "native.log",
            self.logger,
        )
        self.process = Mock(pid=1234, returncode=None)
        self.process.wait = AsyncMock(return_value=0)

    async def test_readiness_requires_owned_process_and_audio_callbacks(self):
        self.service._process = self.process
        self.service._session = "our-session"
        diagnostics = {
            "platform": "coreaudio",
            "session": "our-session",
            "pid": 1234,
            "output_uid": "headphones-uid",
            "audio_ready": True,
        }
        with patch.object(self.service, "_read_diagnostics", return_value=diagnostics):
            self.assertTrue(await self.service.output_ready())
            self.assertEqual(await self.service.current_output(), "headphones-uid")
            for key, bad in (
                ("session", "another-session"),
                ("pid", 999),
                ("output_uid", None),
                ("audio_ready", False),
                ("platform", "pipewire"),
            ):
                previous = diagnostics[key]
                diagnostics[key] = bad
                self.assertFalse(await self.service.output_ready())
                diagnostics[key] = previous
            self.process.returncode = 1
            self.assertFalse(await self.service.output_ready())

    async def test_start_follows_default_output_and_waits_for_readiness(self):
        with (
            patch(
                "ear_tuner.macos_service.asyncio.create_subprocess_exec",
                AsyncMock(return_value=self.process),
            ) as create,
            patch.object(
                self.service, "output_ready", AsyncMock(side_effect=[False, True])
            ),
        ):
            self.assertTrue(await self.service.execute("start"))
        args = create.call_args.args
        self.assertEqual(
            args[:5],
            (
                "/native/ear_tuner_macos",
                "--session",
                self.service._session,
                "--watch-host",
            ),
        )
        self.assertEqual(create.call_args.kwargs["stdin"], asyncio.subprocess.PIPE)
        await self.service.execute("stop")
        self.process.terminate.assert_called_once()
        self.process.wait.assert_awaited_once()

    async def test_start_failure_is_reported_and_child_is_reaped(self):
        self.process.returncode = 1
        with patch(
            "ear_tuner.macos_service.asyncio.create_subprocess_exec",
            AsyncMock(return_value=self.process),
        ):
            self.assertFalse(await self.service.execute("start"))
        self.assertIsNone(self.service._process)
        self.logger.error.assert_called_once()

    async def test_cancelling_start_terminates_only_the_owned_child(self):
        entered = asyncio.Event()

        async def ready():
            if self.service._process is not None:
                entered.set()
                await asyncio.Future()
            return False

        with (
            patch(
                "ear_tuner.macos_service.asyncio.create_subprocess_exec",
                AsyncMock(return_value=self.process),
            ),
            patch.object(self.service, "output_ready", ready),
        ):
            task = asyncio.create_task(self.service.execute("start"))
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.process.terminate.assert_called_once()
        self.process.wait.assert_awaited_once()

    async def test_unresponsive_owned_child_is_killed_after_timeout(self):
        self.service._process = self.process
        self.process.wait.side_effect = [asyncio.TimeoutError(), 0]
        self.assertTrue(await self.service.execute("stop"))
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()
        self.assertIsNone(self.service._process)
        self.logger.warning.assert_called_once()

    async def test_cancellation_during_spawn_still_reaps_the_child(self):
        entered = asyncio.Event()
        finish = asyncio.Event()

        async def create(*_args, **_kwargs):
            entered.set()
            await finish.wait()
            return self.process

        with patch("ear_tuner.macos_service.asyncio.create_subprocess_exec", create):
            task = asyncio.create_task(self.service.execute("start"))
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        self.process.terminate.assert_called_once()
        self.process.wait.assert_awaited_once()

    async def test_shutdown_serializes_with_inflight_startup(self):
        entered = asyncio.Event()
        finish = asyncio.Event()

        async def ready():
            if self.service._process is None:
                return False
            entered.set()
            await finish.wait()
            return True

        with (
            patch(
                "ear_tuner.macos_service.asyncio.create_subprocess_exec",
                AsyncMock(return_value=self.process),
            ),
            patch.object(self.service, "output_ready", ready),
        ):
            start = asyncio.create_task(self.service.execute("start"))
            await asyncio.wait_for(entered.wait(), 1)
            stop = asyncio.create_task(self.service.execute("stop"))
            await asyncio.sleep(0)
            self.assertFalse(stop.done())
            finish.set()
            self.assertEqual(await asyncio.gather(start, stop), [True, True])
        self.process.terminate.assert_called_once()

    async def test_control_client_does_not_update_an_unowned_backend(self):
        client = MacOSBackendClient(self.service, self.logger)
        with patch.object(client, "_request", AsyncMock()) as request:
            self.assertFalse(await client.is_healthy())
            self.assertFalse(await client.apply_ear_tuner(DEFAULT_EAR_TUNER))
        request.assert_not_awaited()
        self.logger.warning.assert_called_once()

    async def test_truncated_diagnostics_are_not_reported_as_ready(self):
        self.service._process = self.process
        with patch.object(
            self.service,
            "_read_diagnostics",
            side_effect=http.client.IncompleteRead(b'{"audio_ready":'),
        ):
            self.assertFalse(await self.service.output_ready())

    async def test_desktop_start_failure_preserves_settings(self):
        settings = Mock()
        plugin = MacOSDesktopPlugin(settings, self.service, self.logger)
        with patch.object(self.service, "execute", AsyncMock(return_value=False)):
            with self.assertRaisesRegex(RuntimeError, "Audio startup failed"):
                await plugin.restore()
        settings.setSetting.assert_not_called()

    async def test_spatial_switch_restores_previous_backend_if_start_fails(self):
        root = Path(self.temporary.name)
        paths = (root / "standard", root / "spatial")
        for path in paths:
            path.touch()
        self.service.executable = paths[0]
        settings = Mock()
        settings.getSetting.return_value = DEFAULT_EAR_TUNER
        plugin = MacOSDesktopPlugin(
            settings,
            self.service,
            self.logger,
            native_window=True,
            spatial_backends=paths,
        )
        plugin._stopped = False
        with patch.object(
            plugin, "_apply_profile", AsyncMock(side_effect=[True, False, True])
        ) as apply:
            self.assertFalse(await plugin.set_spatial_limiter(True, False))
        self.assertEqual(apply.await_count, 3)
        self.assertEqual(self.service.executable, paths[0])
        self.assertEqual(
            await plugin.get_spatial_limiter(), {"available": True, "enabled": False}
        )
        settings.setSetting.assert_not_called()

    async def test_native_power_waits_for_explicit_enable_and_retries_failed_capture(
        self,
    ):
        entered = asyncio.Event()
        release = asyncio.Event()

        async def execute(command):
            if command == "start" and not release.is_set():
                entered.set()
                await release.wait()
                return False
            return True

        settings = Mock()
        settings.getSetting.return_value = DEFAULT_EAR_TUNER | {"enabled": True}
        plugin = MacOSDesktopPlugin(
            settings, self.service, self.logger, native_window=True, at_login=True
        )
        with (
            patch.object(self.service, "execute", side_effect=execute),
            patch.object(self.service, "output_ready", return_value=True),
            patch.object(
                plugin._backend, "apply_ear_tuner", return_value=True
            ) as apply,
        ):
            try:
                await asyncio.wait_for(plugin.restore(), 1)
                await plugin.health_check(resumed=True)
                self.assertFalse(entered.is_set())
                off = await plugin.get_ear_tuner()
                self.assertFalse(off["enabled"])
                self.assertFalse(await plugin.set_audio_service(True))
                self.assertFalse(await plugin.set_ear_tuner({"enabled": True}))
                self.assertFalse(entered.is_set())
                enable = {**off, "enabled": True, "expected": off}
                request = asyncio.create_task(plugin.set_ear_tuner(enable))
                await asyncio.wait_for(entered.wait(), 1)
                self.assertEqual(await plugin.audio_state(), "starting")
                release.set()
                self.assertFalse(await request)
                self.assertEqual(await plugin.audio_state(), "start_failed")
                self.assertFalse((await plugin.get_ear_tuner())["enabled"])
                self.assertTrue(await plugin.set_ear_tuner(enable))
                self.assertEqual(await plugin.audio_state(), "enabled")
                apply.assert_awaited_once_with(settings.getSetting.return_value)
                settings.setSetting.assert_not_called()
            finally:
                await plugin.stop()

    async def test_failed_tuning_save_rolls_back_enable_but_never_undoes_disable(self):
        settings = SettingsManager("settings", self.temporary.name)
        settings.setSetting("ear_tuner", DEFAULT_EAR_TUNER)
        plugin = MacOSDesktopPlugin(
            settings, self.service, self.logger, native_window=True
        )
        with (
            patch.object(self.service, "execute", return_value=True) as execute,
            patch.object(self.service, "current_output", return_value="speakers"),
            patch.object(
                plugin._backend, "apply_ear_tuner", return_value=True
            ) as apply,
            patch.object(Path, "replace", side_effect=PermissionError("read only")),
        ):
            await plugin.restore()
            try:
                off = await plugin.get_ear_tuner()
                on = {**off, "enabled": True}
                self.assertFalse(
                    await plugin.set_ear_tuner({**on, "left_level": 3, "expected": off})
                )
                self.assertEqual(await plugin.audio_state(), "stopped")
                self.assertEqual(await plugin.get_ear_tuner(), off)
                self.assertEqual(
                    [c.args[0] for c in execute.await_args_list], ["start", "stop"]
                )

                self.assertTrue(await plugin.set_ear_tuner({**on, "expected": off}))
                self.assertFalse(
                    await plugin.set_ear_tuner({**on, "left_level": 3, "expected": on})
                )
                apply.assert_awaited_with(on)
                self.assertEqual(await plugin.get_ear_tuner(), on)
                self.assertFalse(
                    await plugin.set_ear_tuner({**off, "left_level": 3, "expected": on})
                )
                self.assertEqual(await plugin.get_ear_tuner(), off)
                self.assertEqual(await plugin.audio_state(), "stopped")
                execute.assert_awaited_with("stop")
            finally:
                await plugin.stop()

    async def test_desktop_stops_monitor_and_native_process(self):
        plugin = MacOSDesktopPlugin(Mock(), self.service, self.logger)
        with (
            patch.object(plugin, "start", AsyncMock(return_value=True)),
            patch.object(self.service, "output_ready", AsyncMock(return_value=True)),
            patch.object(
                self.service, "execute", AsyncMock(return_value=True)
            ) as execute,
        ):
            await plugin.restore()
            self.assertIsNotNone(plugin._monitor)
            self.assertTrue(await plugin.stop())
        self.assertTrue(plugin._monitor.cancelled())
        execute.assert_awaited_once_with("stop")

    async def test_desktop_reports_audio_failure_during_settings_restore(self):
        plugin = MacOSDesktopPlugin(Mock(), self.service, self.logger)
        with (
            patch.object(plugin, "start", AsyncMock(return_value=True)),
            patch.object(self.service, "output_ready", AsyncMock(return_value=False)),
        ):
            with self.assertRaisesRegex(RuntimeError, "Settings restore failed"):
                await plugin.restore()
        self.assertIsNone(plugin._monitor)


class MacOSProcessIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.mode = self.root / "mode"
        self.mode.write_text("normal")
        self.record = self.root / "controls.json"
        self.logger = Mock()
        self.service = MacOSAudioService(
            Path("/test/native"),
            self.root / "native.log",
            self.logger,
        )
        self.port = 0
        self.children = []
        self.ignore_term = False
        self.real_create = asyncio.create_subprocess_exec
        self.spawn_patch = patch(
            "ear_tuner.macos_service.asyncio.create_subprocess_exec",
            side_effect=self._launch_helper,
        )
        self.spawn_patch.start()
        self.addCleanup(self.spawn_patch.stop)
        for name in ("DIAGNOSTICS_URL", "CONTROL_URL"):
            patcher = patch.object(macos_service, name, getattr(macos_service, name))
            patcher.start()
            self.addCleanup(patcher.stop)

    async def asyncTearDown(self):
        try:
            await asyncio.wait_for(self.service.execute("stop"), 8)
        finally:
            for child in self.children:
                if child.returncode is None:
                    child.kill()
                await asyncio.wait_for(child.wait(), 3)
            self.temporary.cleanup()

    async def _launch_helper(self, _executable, *arguments, **keywords):
        port_file = self.root / f"port-{len(self.children)}"
        options = ["--ignore-term"] if self.ignore_term else []
        process = await self.real_create(
            sys.executable,
            "-c",
            NATIVE_HELPER,
            "--port",
            str(self.port),
            "--port-file",
            str(port_file),
            "--mode-file",
            str(self.mode),
            "--record-file",
            str(self.record),
            *options,
            *arguments,
            **keywords,
        )
        self.children.append(process)
        deadline = asyncio.get_running_loop().time() + 3
        while not port_file.exists():
            if process.returncode is not None:
                self.fail((self.root / "native.log").read_text())
            if asyncio.get_running_loop().time() > deadline:
                self.fail("Native helper did not publish its local port")
            await asyncio.sleep(0.01)
        self.port = int(port_file.read_text())
        macos_service.DIAGNOSTICS_URL = (
            f"http://127.0.0.1:{self.port}/api/v1/diagnostics"
        )
        macos_service.CONTROL_URL = f"http://127.0.0.1:{self.port}/api/v1/control"
        return process

    async def test_real_child_is_shared_by_concurrent_starts_and_reaped_on_stop(self):
        results = await asyncio.wait_for(
            asyncio.gather(*(self.service.execute("start") for _ in range(8))), 5
        )
        self.assertEqual(results, [True] * 8)
        self.assertEqual(len(self.children), 1)
        client = MacOSBackendClient(self.service, self.logger)
        settings = DEFAULT_EAR_TUNER | {
            "enabled": True,
            "separate_channels": True,
            "left_mode": 1,
            "right_mode": 3,
        }
        self.assertTrue(await client.apply_ear_tuner(settings))
        sent = json.loads(self.record.read_text())
        self.assertEqual(sent["focus_enabled"], ["1"])
        self.assertEqual(sent["left_mode"], ["1"])
        self.assertEqual(sent["right_mode"], ["3"])
        self.assertEqual(
            await asyncio.gather(*(self.service.execute("stop") for _ in range(8))),
            [True] * 8,
        )
        self.assertIsNotNone(self.children[0].returncode)
        self.assertFalse(await client.is_healthy())

    async def test_spatial_switch_restarts_only_when_active_and_keeps_profile(self):
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await self.service.execute("stop"))
        paths = (self.root / "standard", self.root / "spatial")
        for path in paths:
            path.touch()
        self.service.executable = paths[0]
        settings = SettingsManager("settings", str(self.root))
        profile = DEFAULT_EAR_TUNER | {
            "enabled": False,
            "separate_channels": True,
            "left_mode": 2,
            "right_mode": 0,
            "left_level": 3,
        }
        settings.setSetting("ear_tuner", profile)
        plugin = MacOSDesktopPlugin(
            settings,
            self.service,
            self.logger,
            native_window=True,
            spatial_backends=paths,
        )
        await plugin.restore()
        try:
            self.assertTrue(await plugin.set_spatial_limiter(True, False))
            self.assertEqual(len(self.children), 1)
            self.assertEqual(self.service.executable, paths[1])
            self.assertFalse(await plugin.set_spatial_limiter(False, False))
            off = await plugin.get_ear_tuner()
            self.assertTrue(
                await plugin.set_ear_tuner({**off, "enabled": True, "expected": off})
            )
            self.assertEqual(len(self.children), 2)
            self.assertTrue(await plugin.set_spatial_limiter(False, True))
            self.assertEqual(len(self.children), 3)
            self.assertIsNotNone(self.children[1].returncode)
            self.assertEqual(self.service.executable, paths[0])
            self.assertEqual(await plugin.audio_state(), "enabled")
            sent = json.loads(self.record.read_text())
            self.assertEqual(sent["left_mode"], ["2"])
            self.assertEqual(sent["right_mode"], ["0"])
            self.assertEqual(sent["left_level"], ["3"])
            self.assertEqual(settings.getSetting("ear_tuner"), profile)
        finally:
            await plugin.stop()

    async def test_real_truncated_and_foreign_diagnostics_block_control_updates(self):
        self.assertTrue(await self.service.execute("start"))
        client = MacOSBackendClient(self.service, self.logger)
        for mode in ("truncated", "foreign", "not-ready"):
            self.mode.write_text(mode)
            self.assertFalse(await self.service.output_ready())
            self.assertFalse(await client.apply_ear_tuner(DEFAULT_EAR_TUNER))
            self.assertFalse(self.record.exists())

    async def test_real_child_that_never_becomes_ready_is_stopped_at_deadline(self):
        self.mode.write_text("not-ready")
        with patch.object(macos_service, "FIRST_START_TIMEOUT", 0.4):
            self.assertFalse(
                await asyncio.wait_for(self.service.execute("start"), timeout=3)
            )
        self.assertEqual(len(self.children), 1)
        self.assertIsNotNone(self.children[0].returncode)
        self.assertIsNone(self.service._process)
        self.logger.error.assert_called_once()

    async def test_slow_approval_after_denial_does_not_time_out_at_ten_seconds(self):
        self.mode.write_text("denied")
        self.assertFalse(await self.service.execute("start"))
        self.assertIsNotNone(self.children[0].returncode)
        self.mode.write_text("not-ready")
        start = asyncio.create_task(self.service.execute("start"))
        await asyncio.sleep(11)
        self.mode.write_text("normal")
        self.assertTrue(await asyncio.wait_for(start, 3))
        self.assertTrue(await self.service.output_ready())
        self.assertEqual(len(self.children), 2)

    async def test_quit_interrupts_pending_mac_permission_and_reaps_child(self):
        self.mode.write_text("not-ready")
        settings = SettingsManager("settings", str(self.root))
        plugin = MacOSDesktopPlugin(
            settings, self.service, self.logger, native_window=True
        )
        await plugin.restore()
        off = await plugin.get_ear_tuner()
        start = asyncio.create_task(
            plugin.set_ear_tuner({**off, "enabled": True, "expected": off})
        )
        try:

            async def wait_for_child():
                while self.service._process is None:
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_child(), 3)
            self.assertEqual(await plugin.audio_state(), "starting")
        finally:
            self.assertTrue(await asyncio.wait_for(plugin.stop(), 2))
        self.assertFalse(await start)
        self.assertIsNotNone(self.children[0].returncode)

    async def test_mono_call_resumes_only_while_enabled_and_reapplies_tuning(self):
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await self.service.execute("stop"))
        settings = SettingsManager("settings", str(self.root))
        plugin = MacOSDesktopPlugin(
            settings, self.service, self.logger, native_window=True
        )
        options = DesktopOptions(self.root)
        await plugin.restore()
        try:
            self.mode.write_text("mono")
            with self.assertRaises(RuntimeError):
                await _menu_action(plugin, options, "enable")
            self.assertEqual(await plugin.audio_state(), "no_stereo")
            self.mode.write_text("bluetooth")
            await plugin.health_check()
            self.assertIsNone(self.service._process)
            await _menu_action(plugin, options, "enable")
            for disable in (False, True):
                self.mode.write_text("mono")
                await plugin.health_check()
                self.assertEqual(await plugin.audio_state(), "waiting_stereo")
                self.assertIsNone(self.service._process)
                if disable:
                    await _menu_action(plugin, options, "bypass")
                else:
                    on = await plugin.get_ear_tuner()
                    self.assertTrue(
                        await plugin.set_ear_tuner(
                            {**on, "left_level": 3, "expected": on}
                        )
                    )
                self.record.unlink(missing_ok=True)
                self.mode.write_text("bluetooth")
                await plugin.health_check()
                if disable:
                    self.assertEqual(await plugin.audio_state(), "stopped")
                    self.assertIsNone(self.service._process)
                    self.assertFalse(self.record.exists())
                else:
                    self.assertEqual(await plugin.audio_state(), "enabled")
                    self.assertEqual(
                        json.loads(self.record.read_text())["left_level"], ["3"]
                    )
        finally:
            await plugin.stop()

    async def test_real_child_ignoring_termination_is_killed_and_reaped(self):
        self.ignore_term = True
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await asyncio.wait_for(self.service.execute("stop"), 8))
        self.assertEqual(self.children[0].returncode, -9)
        self.logger.warning.assert_called_once()

    async def test_failed_initial_apply_reaps_child_without_disabling_saved_profile(
        self,
    ):
        self.assertTrue(await self.service.execute("start"))
        self.mode.write_text("bad-control")
        settings = SettingsManager("settings", str(self.root))
        saved = DEFAULT_EAR_TUNER | {"enabled": True, "left_mode": 4}
        settings.setSetting("ear_tuner", saved)
        plugin = MacOSDesktopPlugin(settings, self.service, self.logger)

        with self.assertRaises(RuntimeError):
            await plugin.restore()

        self.assertIsNotNone(self.children[0].returncode)
        settings.read()
        self.assertEqual(settings.getSetting("ear_tuner"), saved)

    async def test_monitor_recovers_real_child_and_reapplies_saved_settings(self):
        self.assertTrue(await self.service.execute("start"))
        settings = SettingsManager("settings", str(self.root))
        settings.setSetting("ear_tuner", DEFAULT_EAR_TUNER | {"enabled": True})
        plugin = MacOSDesktopPlugin(settings, self.service, self.logger)
        try:
            await plugin.restore()
            self.record.unlink()
            self.children[0].kill()
            await self.children[0].wait()
            deadline = asyncio.get_running_loop().time() + 8
            while len(self.children) < 2 or not await self.service.output_ready():
                if asyncio.get_running_loop().time() > deadline:
                    self.fail("Health monitor did not restart the owned native child")
                await asyncio.sleep(0.05)
            while not self.record.exists() or json.loads(self.record.read_text()).get(
                "focus_enabled"
            ) != ["1"]:
                if asyncio.get_running_loop().time() > deadline:
                    self.fail("Saved controls were not reapplied after restart")
                await asyncio.sleep(0.05)
            self.assertTrue(settings.getSetting("ear_tuner")["enabled"])
        finally:
            self.assertTrue(await plugin.stop())
        self.assertTrue(all(child.returncode is not None for child in self.children))

    async def test_native_menu_and_window_share_session_power_and_saved_tuning(self):
        # Reserve the helper's loopback endpoint before constructing the control client.
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await self.service.execute("stop"))
        settings = SettingsManager("settings", str(self.root))
        options = DesktopOptions(self.root, background_by_default=True)
        plugin = MacOSDesktopPlugin(
            settings, self.service, self.logger, native_window=True
        )
        try:
            await plugin.restore()
            off = await plugin.get_ear_tuner()
            tuned = {**off, "left_level": 3}
            self.assertTrue(await plugin.set_ear_tuner({**tuned, "expected": off}))
            self.assertFalse(
                await plugin.set_ear_tuner({**off, "enabled": True, "expected": off})
            )
            self.assertEqual(len(self.children), 1)
            state = await _menu_action(plugin, options, "enable")
            self.assertEqual(state["audio"], "enabled")
            self.assertEqual(json.loads(self.record.read_text())["left_level"], ["3"])
            on = await plugin.get_ear_tuner()
            self.assertTrue(on["enabled"])
            self.assertTrue(await plugin.set_ear_tuner({**tuned, "expected": on}))
            self.assertIsNotNone(self.children[-1].returncode)
            await plugin.health_check(resumed=True)
            self.assertEqual(len(self.children), 2)
            self.assertEqual(
                (await _menu_action(plugin, options, "status"))["audio"], "stopped"
            )
            self.assertEqual(settings.getSetting("ear_tuner"), tuned)
        finally:
            await plugin.stop()
        self.assertFalse(
            await plugin.set_ear_tuner({**tuned, "enabled": True, "expected": tuned})
        )

    async def test_mac_acceptance_sequence_recovers_output_and_releases_capture(self):
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await self.service.execute("stop"))
        settings = SettingsManager("settings", str(self.root))
        settings.setSetting("ear_tuner", {**DEFAULT_EAR_TUNER, "enabled": True})
        counters = dict(sample_rate=48000, callbacks=1, dry_frames=0, boosted_frames=0)
        diagnostics = self.service._read_diagnostics
        phases = []

        async def simulate_playback(_tone):
            if self.service._process is None:
                phases.append("off")
                return
            controls = json.loads(self.record.read_text())
            self.assertEqual(controls["focus_enabled"], ["1"])
            self.assertEqual(controls["left_mode"], controls["right_mode"])
            if controls["left_mode"] == ["0"]:
                phases.append("dry")
                counters["dry_frames"] += 24000
            else:
                self.assertEqual(controls["left_mode"], ["4"])
                self.assertEqual(controls["left_level"], ["3"])
                self.assertEqual(controls["right_level"], ["3"])
                phases.append(self.mode.read_text())
                counters["boosted_frames"] += 24000
            counters["callbacks"] += 100

        def change_output():
            self.mode.write_text("bluetooth")
            self.children[-1].terminate()

        with (
            patch.object(macos_smoke, "play", simulate_playback),
            patch.object(macos_smoke, "request_switch", change_output),
            patch.object(
                self.service, "_read_diagnostics", lambda: diagnostics() | counters
            ),
        ):
            await asyncio.wait_for(
                macos_smoke.check_audio(
                    self.service, settings, self.root / "mock.wav", True
                ),
                timeout=12,
            )
        self.assertEqual(
            phases,
            ["off", "dry", "normal", "bluetooth", "bluetooth", "off", "bluetooth"],
        )
        self.assertTrue(all(child.returncode is not None for child in self.children))

    async def test_mac_probe_rejects_silent_callbacks_and_stops_child(self):
        self.assertTrue(await self.service.execute("start"))
        self.assertTrue(await self.service.execute("stop"))
        settings = SettingsManager("settings", str(self.root))
        diagnostics = self.service._read_diagnostics
        counters = dict(sample_rate=48000, callbacks=1, dry_frames=0)

        async def silence(_tone):
            counters["callbacks"] += 100

        with (
            patch.object(macos_smoke, "play", silence),
            patch.object(
                self.service, "_read_diagnostics", lambda: diagnostics() | counters
            ),
            self.assertRaisesRegex(RuntimeError, "Insufficient dry_frames"),
        ):
            await macos_smoke.check_audio(
                self.service, settings, self.root / "mock.wav", False
            )
        self.assertIsNone(self.service._process)
        self.assertIsNotNone(self.children[-1].returncode)

    async def test_transition_check_keeps_tone_running_and_releases_capture(self):
        settings = SettingsManager("settings", str(self.root))
        settings.setSetting("ear_tuner", {**DEFAULT_EAR_TUNER, "enabled": True})
        player = Mock(returncode=None)
        player.wait = AsyncMock(return_value=0)
        player.terminate.side_effect = lambda: setattr(player, "returncode", -15)

        with (
            patch.object(
                macos_smoke, "start_transition_tone", AsyncMock(return_value=player)
            ),
            patch.object(macos_smoke, "transition_pause", AsyncMock()) as pause,
        ):
            await macos_smoke.check_transition(
                self.service, settings, self.root / "mock.wav"
            )
        self.assertEqual(pause.await_count, 5)
        self.assertEqual(len(self.children), 2)
        self.assertTrue(all(child.returncode is not None for child in self.children))
        self.assertIsNone(self.service._process)
        player.terminate.assert_called_once()
        player.wait.assert_awaited_once()

    async def test_transition_check_releases_capture_if_tone_ends(self):
        settings = SettingsManager("settings", str(self.root))
        player = Mock(returncode=None)
        player.wait = AsyncMock(return_value=1)
        pauses = 0

        async def end_tone():
            nonlocal pauses
            pauses += 1
            if pauses == 2:
                player.returncode = 1

        with (
            patch.object(
                macos_smoke, "start_transition_tone", AsyncMock(return_value=player)
            ),
            patch.object(macos_smoke, "transition_pause", end_tone),
            self.assertRaisesRegex(RuntimeError, "test tone ended"),
        ):
            await macos_smoke.check_transition(
                self.service, settings, self.root / "mock.wav"
            )
        self.assertIsNone(self.service._process)
        self.assertEqual(len(self.children), 1)
        self.assertIsNotNone(self.children[0].returncode)
        player.wait.assert_awaited_once()

    async def test_manual_stop_and_start_release_child_and_restore_controls(self):
        settings = SettingsManager("settings", str(self.root))
        settings.setSetting("ear_tuner", DEFAULT_EAR_TUNER | {"enabled": True})
        self.assertTrue(await self.service.execute("start"))
        plugin = MacOSDesktopPlugin(settings, self.service, self.logger)
        try:
            await plugin.restore()
            self.assertTrue(await plugin.set_audio_service(False))
            self.assertIsNotNone(self.children[0].returncode)
            await asyncio.sleep(2.2)
            self.assertEqual(len(self.children), 1)
            self.record.unlink()
            self.assertTrue(await plugin.set_audio_service(True))
            self.assertEqual(len(self.children), 2)
            self.assertEqual(
                json.loads(self.record.read_text())["focus_enabled"], ["1"]
            )
            self.assertTrue(settings.getSetting("ear_tuner")["enabled"])
        finally:
            await plugin.stop()

    async def test_malformed_control_response_is_an_explicit_failure(self):
        self.assertTrue(await self.service.execute("start"))
        self.mode.write_text("bad-control")
        client = MacOSBackendClient(self.service, self.logger)
        self.assertFalse(await client.apply_ear_tuner(DEFAULT_EAR_TUNER))
        self.assertFalse(await client.is_healthy())
        self.logger.warning.assert_called_once()


if __name__ == "__main__":
    unittest.main()
