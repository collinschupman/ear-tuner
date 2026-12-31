import asyncio
import http.client
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import run_desktop_server


class FakePlugin:
    def __init__(self):
        self.ear_tuner = {"enabled": False, "left_mode": 2}
        self.applied_values = []
        self.apply_result = True
        self.restored = False
        self.stopped = False
        self.loops = []

    async def restore(self):
        self.loops.append(asyncio.get_running_loop())
        self.restored = True

    async def get_ear_tuner(self):
        self.loops.append(asyncio.get_running_loop())
        return self.ear_tuner

    async def get_service_status(self):
        self.loops.append(asyncio.get_running_loop())
        return {"backend_running": False, "output_ready": False}

    async def set_ear_tuner(self, value):
        self.loops.append(asyncio.get_running_loop())
        self.applied_values.append(value)
        return self.apply_result

    async def stop(self) -> bool:
        self.loops.append(asyncio.get_running_loop())
        self.stopped = True
        return True


class DesktopServerTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.web_root = self.root / "dist-web"
        self.web_root.mkdir()
        (self.web_root / "index.html").write_text("<h1>UI</h1>", encoding="utf-8")
        self.plugin = FakePlugin()
        self.ready = threading.Event()
        self.server_holder = []
        self.thread = None

    def tearDown(self):
        if self.server_holder:
            self.server_holder[0].shutdown()
        if self.thread:
            self.thread.join(timeout=3)
        self.tempdir.cleanup()

    def _start_server(self):
        real_server = __import__("http.server").server.ThreadingHTTPServer

        def create_server(address, handler):
            server = real_server((address[0], 0), handler)
            self.server_holder.append(server)
            self.ready.set()
            return server

        self.thread = threading.Thread(
            target=run_desktop_server,
            args=(str(self.root), lambda: self.plugin, "127.0.0.1", 0),
            daemon=True,
        )
        with patch(
            "ear_tuner.desktop_server.ThreadingHTTPServer", side_effect=create_server
        ):
            self.thread.start()
            self.assertTrue(self.ready.wait(timeout=3))
        self.host, self.port = self.server_holder[0].server_address

    def _request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=2)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def test_routes_static_files_gets_posts_and_validation(self):
        self._start_server()
        self.assertTrue(self.plugin.restored)

        status, body, headers = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"<h1>UI</h1>")
        self.assertEqual(headers["Cache-Control"], "no-store")

        status, body, _ = self._request("GET", "/api/ear-tuner")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), self.plugin.ear_tuner)

        status, body, _ = self._request("GET", "/api/service-status")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["backend_running"])

        payload = {"enabled": True, "left_mode": 4}
        status, body, _ = self._request(
            "POST",
            "/api/ear-tuner",
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"applied": True})
        self.assertEqual(self.plugin.applied_values, [payload])

        self.plugin.apply_result = False
        status, body, _ = self._request("POST", "/api/ear-tuner", json.dumps(payload))
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body), {"applied": False})

        status, body, _ = self._request("POST", "/api/unknown")
        self.assertEqual(status, 404)

        for invalid_body in ("", "not json", "[]", "null"):
            status, body, _ = self._request("POST", "/api/ear-tuner", invalid_body)
            self.assertEqual(status, 400)
            self.assertIn("error", json.loads(body))

        too_large = " " * (16 * 1024 + 1)
        status, body, _ = self._request("POST", "/api/ear-tuner", too_large)
        self.assertEqual(status, 400)
        self.assertIn("invalid request size", json.loads(body)["error"])

        status, _, _ = self._request("GET", "/missing-file")
        self.assertEqual(status, 404)

    def test_stop_runs_when_server_is_shutdown(self):
        self._start_server()

        self.server_holder[0].shutdown()
        self.thread.join(timeout=3)

        self.assertFalse(self.thread.is_alive())
        self.assertTrue(self.plugin.stopped)

    def test_audio_control_is_only_available_for_supported_plugins(self):
        self._start_server()
        self.assertEqual(self._request("GET", "/api/audio-service")[0], 404)
        self.assertEqual(self._request("POST", "/api/audio-service", "{}")[0], 404)
        self.assertEqual(self._request("GET", "/api/windows-output")[0], 404)
        self.assertEqual(self._request("POST", "/api/desktop-menu", "{}")[0], 403)
        self.assertEqual(self._request("GET", "/api/spatial-limiter")[0], 404)
        self.assertEqual(self._request("POST", "/api/spatial-limiter", "{}")[0], 404)

    def test_spatial_control_requires_mac_host_origin_and_matching_boolean_fields(self):
        self.plugin.on_demand = True
        self.plugin.get_spatial_limiter = AsyncMock(
            return_value={"available": True, "enabled": False}
        )
        self.plugin.set_spatial_limiter = AsyncMock(return_value=True)
        self._start_server()
        status, body, _ = self._request("GET", "/api/spatial-limiter")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"available": True, "enabled": False})
        payload = {"enabled": True, "expected": False}
        headers = {"Content-Type": "application/json"}
        self.assertEqual(
            self._request("POST", "/api/spatial-limiter", json.dumps(payload), headers)[
                0
            ],
            403,
        )
        headers["Origin"] = f"http://{self.host}:{self.port}"
        self.assertEqual(
            self._request("POST", "/api/spatial-limiter", json.dumps(payload), headers)[
                0
            ],
            200,
        )
        self.plugin.set_spatial_limiter.assert_awaited_once_with(True, False)
        for invalid in (
            {"enabled": 1, "expected": False},
            {"enabled": True},
            {**payload, "extra": False},
        ):
            self.assertEqual(
                self._request(
                    "POST", "/api/spatial-limiter", json.dumps(invalid), headers
                )[0],
                400,
            )

    def test_on_demand_power_accepts_only_same_origin_profile_updates(self):
        self.plugin.on_demand = True
        self.plugin.audio_state = AsyncMock(return_value="stopped")
        self.plugin.set_audio_service = AsyncMock()
        self._start_server()
        status = json.loads(self._request("GET", "/api/audio-service")[1])
        self.assertTrue(status["onDemand"])
        self.plugin.audio_state.return_value = "waiting_stereo"
        paused = json.loads(self._request("GET", "/api/audio-service")[1])
        self.assertTrue(paused["stereoUnavailable"])
        self.assertFalse(paused["running"])
        headers = {"Content-Type": "application/json"}
        self.assertEqual(self._request("POST", "/api/ear-tuner", "{}", headers)[0], 403)
        headers["Origin"] = f"http://{self.host}:{self.port}"
        self.assertEqual(
            self._request("POST", "/api/audio-service", '{"running": true}', headers)[
                0
            ],
            404,
        )
        self.plugin.set_audio_service.assert_not_awaited()
        self.assertEqual(
            self._request("POST", "/api/ear-tuner", '{"enabled": true}', headers)[0],
            200,
        )
        self.assertEqual(self.plugin.applied_values, [{"enabled": True}])

    def test_windows_output_is_explicit_and_does_not_offer_stop_audio(self):
        self.plugin.audio_state = AsyncMock(return_value="reconnecting")
        self.plugin.get_outputs = AsyncMock(
            return_value={"outputs": [], "selected": "usb"}
        )
        self.plugin.set_output = AsyncMock(return_value=True)
        self._start_server()
        status = json.loads(self._request("GET", "/api/audio-service")[1])
        self.assertTrue(status["windowsOutput"])
        self.assertTrue(status["reconnecting"])
        self.assertEqual(self._request("POST", "/api/audio-service", "{}")[0], 404)
        self.assertEqual(
            json.loads(self._request("GET", "/api/windows-output")[1])["selected"],
            "usb",
        )
        headers = {"Content-Type": "application/json"}
        change = '{"uid":"headphones","expected":"usb"}'
        self.assertEqual(
            self._request("POST", "/api/windows-output", change, headers)[0], 403
        )
        headers["Origin"] = f"http://{self.host}:{self.port}"
        self.assertEqual(
            self._request(
                "POST", "/api/windows-output", '{"uid":"headphones"}', headers
            )[0],
            400,
        )
        self.assertEqual(
            self._request("POST", "/api/windows-output", change, headers)[0], 200
        )
        self.plugin.set_output.assert_awaited_once_with("headphones", "usb")

    def test_only_the_current_native_window_can_edit_desktop_options(self):
        client = """
import http.client, json, os, sys
from pathlib import Path
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[-1]), timeout=3)
connection.request("GET", "/api/ear-tuner")
connection.getresponse().read()
def command(action, token, expected=200):
    headers = {"X-Ear-Tuner-Window": token, "Content-Type": "application/json"}
    connection.request("POST", "/api/desktop-menu", json.dumps({"action": action}), headers)
    response = connection.getresponse()
    body = response.read()
    assert response.status == expected, (response.status, body)
    if expected == 200:
        return json.loads(body)
previous = Path(sys.argv[1])
token = os.environ["EAR_TUNER_WINDOW_TOKEN"]
command("login-on", "", 403)
if not previous.exists():
    assert not command("status", token)["background"]
    assert command("background-on", token)["background"]
    previous.write_text(token)
    sys.exit(7)
command("background-off", previous.read_text(), 403)
assert command("status", token)["background"]
assert not command("background-off", token)["background"]
command("enable", token)
command("login-on", token, 503)
"""
        options = DesktopOptions(self.root)
        self.plugin.audio_state = AsyncMock(return_value="bypassed")
        with patch.object(options, "set_login", side_effect=PermissionError) as login:
            run_desktop_server(
                str(self.root),
                lambda: self.plugin,
                port=0,
                window_command=(
                    sys.executable,
                    "-c",
                    client,
                    str(self.root / "previous"),
                ),
                options=options,
            )
        login.assert_called_once_with(True)
        self.assertFalse(options.background)
        self.assertEqual(
            self.plugin.applied_values,
            [
                {
                    **self.plugin.ear_tuner,
                    "enabled": True,
                    "expected": self.plugin.ear_tuner,
                }
            ],
        )
        self.assertTrue(self.plugin.stopped)

    def test_audio_control_validates_commands_and_reports_failures(self):
        commands = []

        async def set_audio_service(running):
            commands.append(running)
            return running

        self.plugin.set_audio_service = set_audio_service
        self._start_server()
        status, body, _ = self._request("GET", "/api/audio-service")
        self.assertEqual((status, json.loads(body)), (200, {"running": False}))
        for value in ("{}", '{"running": 1}', '{"running": false, "extra": 1}'):
            self.assertEqual(
                self._request(
                    "POST",
                    "/api/audio-service",
                    value,
                    {"Content-Type": "application/json"},
                )[0],
                400,
            )
        self.assertEqual(
            self._request("POST", "/api/audio-service", '{"running": false}')[0], 400
        )
        status, body, _ = self._request(
            "POST",
            "/api/audio-service",
            '{"running": false}',
            {"Content-Type": "application/json"},
        )
        self.assertEqual((status, json.loads(body)), (503, {"applied": False}))
        status, body, _ = self._request(
            "POST",
            "/api/audio-service",
            '{"running": true}',
            {"Content-Type": "application/json"},
        )
        self.assertEqual((status, json.loads(body)), (200, {"applied": True}))
        self.assertEqual(commands, [False, True])

    def test_all_plugin_calls_share_one_event_loop(self):
        self._start_server()
        self._request("GET", "/api/ear-tuner")
        self._request("GET", "/api/service-status")
        self._request("POST", "/api/ear-tuner", '{"enabled": true}')
        self.server_holder[0].shutdown()
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(len(self.plugin.loops), 5)
        self.assertTrue(all(loop is self.plugin.loops[0] for loop in self.plugin.loops))

    def test_on_demand_quit_interrupts_a_pending_permission_request(self):
        entered = threading.Event()
        closing = asyncio.Event()

        async def apply(_value):
            entered.set()
            await asyncio.wait_for(closing.wait(), 4)
            return False

        async def stop():
            closing.set()
            return True

        self.plugin.on_demand = True
        self.plugin.set_ear_tuner = apply
        self.plugin.stop = stop
        self._start_server()
        headers = {
            "Origin": f"http://{self.host}:{self.port}",
            "Content-Type": "application/json",
        }
        responses = []
        request = threading.Thread(
            target=lambda: responses.append(
                self._request("POST", "/api/ear-tuner", '{"enabled":true}', headers)[0]
            )
        )
        request.start()
        self.assertTrue(entered.wait(timeout=1))
        self.server_holder[0].shutdown()
        request.join(timeout=2)
        self.thread.join(timeout=2)
        self.assertEqual(responses, [503])
        self.assertFalse(self.thread.is_alive())

    def test_shutdown_finishes_inflight_plugin_calls_before_stopping_the_loop(self):
        entered = threading.Event()
        finish = threading.Event()
        completed = threading.Event()

        async def apply(value):
            entered.set()
            await asyncio.to_thread(finish.wait)
            completed.set()
            return True

        self.plugin.set_ear_tuner = apply
        self._start_server()
        request = threading.Thread(
            target=self._request,
            args=("POST", "/api/ear-tuner", '{"enabled": true}'),
        )
        request.start()
        try:
            self.assertTrue(entered.wait(timeout=1))
            self.server_holder[0].shutdown()
            self.assertFalse(self.plugin.stopped)
        finally:
            finish.set()
            request.join(timeout=2)
            self.thread.join(timeout=3)
        self.assertTrue(completed.is_set())
        self.assertTrue(self.plugin.stopped)
        self.assertFalse(request.is_alive())
        self.assertFalse(self.thread.is_alive())

    def test_copyfile_ignores_client_disconnects(self):
        self._start_server()
        handler_class = self.server_holder[0].RequestHandlerClass
        handler = object.__new__(handler_class)

        class DisconnectedClient:
            def write(self, _data):
                raise BrokenPipeError("client disconnected")

        handler.copyfile(io.BytesIO(b"content"), DisconnectedClient())

    def test_partial_request_body_cannot_prevent_desktop_shutdown(self):
        self._start_server()
        entered = threading.Event()
        handler = self.server_holder[0].RequestHandlerClass
        original = handler.do_POST

        def partial_post(request):
            entered.set()
            return original(request)

        with patch.object(handler, "do_POST", partial_post):
            client = socket.create_connection((self.host, self.port), timeout=1)
            try:
                client.sendall(
                    b"POST /api/ear-tuner HTTP/1.1\r\n"
                    b"Host: localhost\r\nContent-Length: 100\r\n\r\n{"
                )
                self.assertTrue(entered.wait(timeout=1))
                self.server_holder[0].shutdown()
                self.thread.join(timeout=7)
                self.assertFalse(self.thread.is_alive())
                self.assertTrue(self.plugin.stopped)
                self.assertIn(b"408", client.recv(4096))
                self.assertEqual(self.plugin.applied_values, [])
            finally:
                client.shutdown(socket.SHUT_WR)
                client.close()

    def test_window_uses_bound_port_and_closing_it_stops_audio(self):
        client = """
import http.client
import sys
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[-1]), timeout=3)
connection.request("GET", "/api/ear-tuner")
connection.getresponse().read()
connection.request("POST", "/api/ear-tuner", b'{"enabled":true}')
response = connection.getresponse()
response.read()
sys.exit(0 if response.status == 200 else 1)
"""
        run_desktop_server(
            str(self.root),
            lambda: self.plugin,
            port=0,
            window_command=(sys.executable, "-c", client),
        )
        self.assertEqual(self.plugin.applied_values, [{"enabled": True}])
        self.assertTrue(self.plugin.stopped)

    def test_window_failure_stops_audio_and_reports_exit_code(self):
        with self.assertRaisesRegex(RuntimeError, "window exited with code 7"):
            run_desktop_server(
                str(self.root),
                lambda: self.plugin,
                port=0,
                window_command=(sys.executable, "-c", "raise SystemExit(7)"),
            )
        self.assertTrue(self.plugin.stopped)

    def test_loaded_window_reopens_once_on_the_same_audio_session(self):
        client = """
import http.client
import sys
from pathlib import Path
ports = Path(sys.argv[1])
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[-1]), timeout=3)
connection.request("GET", "/api/ear-tuner")
response = connection.getresponse()
response.read()
assert response.status == 200
with ports.open("a") as stream:
    print(sys.argv[-1], file=stream)
attempt = len(ports.read_text().splitlines())
sys.exit([7, int(sys.argv[2]), 0][attempt - 1])
"""
        for second_exit in (0, 8):
            with self.subTest(second_exit=second_exit):
                ports = self.root / f"ports-{second_exit}"
                plugin = FakePlugin()
                plugin.restore = AsyncMock(wraps=plugin.restore)
                plugin.stop = AsyncMock(wraps=plugin.stop)
                command = (sys.executable, "-c", client, str(ports), str(second_exit))
                expected = (
                    self.assertRaisesRegex(RuntimeError, "window exited with code 8")
                    if second_exit
                    else nullcontext()
                )
                with self.assertLogs("ear_tuner.desktop_server", "WARNING"), expected:
                    run_desktop_server(
                        str(self.root), lambda: plugin, port=0, window_command=command
                    )
                first, second = ports.read_text().splitlines()
                self.assertEqual(first, second)
                plugin.restore.assert_awaited_once()
                plugin.stop.assert_awaited_once()

    def test_window_without_settings_request_times_out_and_stops_audio(self):
        with (
            patch("ear_tuner.desktop_server.WINDOW_READY_TIMEOUT_SECONDS", 0),
            self.assertRaisesRegex(RuntimeError, "window timed out loading settings"),
        ):
            run_desktop_server(
                str(self.root),
                lambda: self.plugin,
                port=0,
                window_command=(sys.executable, "-c", "import time; time.sleep(5)"),
            )
        self.assertTrue(self.plugin.stopped)

    def test_shutdown_failure_is_not_a_successful_exit(self):
        self.plugin.stop = AsyncMock(return_value=False)
        with (
            self.assertLogs("ear_tuner.desktop_server", "ERROR"),
            self.assertRaisesRegex(RuntimeError, "stop.*audio"),
        ):
            run_desktop_server(
                str(self.root),
                lambda: self.plugin,
                port=0,
                window_command=(sys.executable, "-c", "pass"),
            )

    def test_keyboard_interrupt_still_closes_server_and_stops_plugin(self):
        fake_server = Mock()
        fake_server.serve_forever.side_effect = KeyboardInterrupt
        with patch(
            "ear_tuner.desktop_server.ThreadingHTTPServer", return_value=fake_server
        ):
            run_desktop_server(str(self.root), lambda: self.plugin, "127.0.0.1", 1234)

        fake_server.server_close.assert_called_once()
        self.assertTrue(self.plugin.stopped)

    def test_startup_restore_error_does_not_create_http_server(self):
        class BrokenPlugin(FakePlugin):
            async def restore(self):
                raise RuntimeError("restore failed")

        plugin = BrokenPlugin()
        with self.assertRaisesRegex(RuntimeError, "restore failed"):
            run_desktop_server(str(self.root), lambda: plugin, "127.0.0.1", 0)
        self.assertFalse(self.server_holder)
        self.assertTrue(plugin.stopped)


if __name__ == "__main__":
    unittest.main()
