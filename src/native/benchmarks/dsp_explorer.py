"""Show the current C++ focus presets in a local interactive diagram."""

import argparse
import cmath
import json
import math
import subprocess
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent


def band_curves(impulse, presets, all_pass):
    # Evaluate the native impulse response directly on a logarithmic grid.
    bands = list(zip(*impulse, strict=True))
    responses = []
    for index in range(301):
        hz = 20 * 1000 ** (index / 300)
        rotation = cmath.exp(-2j * math.pi * hz / 48000)
        response = []
        for band in bands:
            value = 0j
            for sample in reversed(band):
                value = sample + rotation * value
            response.append(value)
        total = sum(response)
        if abs(abs(total) - 1) > 0.0002 if all_pass else abs(total - 1) > 1e-5:
            raise ValueError(f"Filters failed to reconstruct at {hz:g} Hz")
        responses.append(response)

    def magnitude(values):
        return [round(20 * math.log10(abs(v)), 4) for v in values]

    gain, phase = [], []
    for preset in presets:
        weights = [10 ** (db / 20) for db in preset]
        # Sum complex band responses before taking magnitude or unwrapping phase.
        combined = [
            sum(v * w for v, w in zip(row, weights, strict=True)) for row in responses
        ]
        gain.append(magnitude(combined))
        degrees = []
        angle = 0
        for value in combined:
            angle += math.remainder(cmath.phase(value) - angle, math.tau)
            degrees.append(round(math.degrees(angle), 3))
        phase.append(degrees)
    return {
        "bands": [magnitude(b) for b in zip(*responses, strict=True)],
        "gain": gain,
        "phase": phase,
    }


def build_page():
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "dsp_trace"
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                f"-I{HERE.parents[1]}",
                f"-I{HERE.parent / 'core'}",
                HERE / "dsp_trace.cpp",
                "-o",
                probe,
            ],
            check=True,
        )
        rows = subprocess.check_output([probe], text=True).splitlines()
    data = [list(map(float, row.split())) for row in rows]
    if len(data) != 15 + 4 * 1024 or any(len(row) != 4 for row in data):
        raise ValueError("Expected four native band gains and impulse responses")
    presets = data[:15]
    designs = {}
    for index, name in enumerate(("current", "bilinear", "parallel", "lr4")):
        start = 15 + 1024 * index
        designs[name] = band_curves(data[start : start + 1024], presets, name == "lr4")
    chart = {"presets": presets, "designs": designs}
    template = (HERE / "dsp_explorer.html").read_text(encoding="utf-8")
    return template.replace("PRESET_DATA", json.dumps(chart, allow_nan=False)).encode()


def serve(port, open_browser):
    page = build_page()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Ear Tuner DSP explorer: {url}  (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Explorer stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    serve(args.port, not args.no_browser)
