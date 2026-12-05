"""The real showcase opens as a readable, ordered pipeline in Chromium."""

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from examples.capabilities_showcase import create

ROOT = Path(__file__).parents[1]


def test_showcase_root_fit_keeps_three_incoming_wires_ordered(tmp_path):
    notebook = create(tmp_path / "fit-showcase")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "graphimo_web", str(notebook), "--port", str(port), "--no-browser"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail("Graphimo Web showcase did not start")

        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                    pytest.skip("Browser environment policy blocks localhost navigation; run on desktop.")
                raise

            expect(page.locator(".node")).to_have_count(4)
            metrics = page.evaluate("""() => {
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const nodes = [...document.querySelectorAll('.node')].map(node => ({
                    name: node.querySelector('.node-header strong')?.textContent,
                    rect: node.getBoundingClientRect().toJSON(),
                }));
                const paths = [...document.querySelectorAll('#edges path')];
                const curves = paths.filter((_, index) => index % 3 === 1);
                const samples = curves.map(path => {
                    const length = path.getTotalLength();
                    return Array.from({length: 65}, (_, index) => {
                        const point = path.getPointAtLength(length * index / 64);
                        const matrix = path.getScreenCTM();
                        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
                        return [screen.x, screen.y];
                    });
                });
                function intersection(a, b, c, d) {
                    const cross = (u, v) => u[0] * v[1] - u[1] * v[0];
                    const r = [b[0] - a[0], b[1] - a[1]], s = [d[0] - c[0], d[1] - c[1]];
                    const den = cross(r, s);
                    if (Math.abs(den) < 1e-6) return false;
                    const q = [c[0] - a[0], c[1] - a[1]];
                    const t = cross(q, s) / den, u = cross(q, r) / den;
                    return t > .04 && t < .96 && u > .04 && u < .96;
                }
                const crossings = [];
                for (let first = 0; first < samples.length; first++)
                    for (let second = first + 1; second < samples.length; second++)
                        for (let a = 1; a < samples[first].length; a++)
                            for (let b = 1; b < samples[second].length; b++)
                                if (intersection(samples[first][a - 1], samples[first][a],
                                    samples[second][b - 1], samples[second][b]))
                                    crossings.push([first, second]);
                const left = Math.min(...nodes.map(node => node.rect.left));
                const right = Math.max(...nodes.map(node => node.rect.right));
                const top = Math.min(...nodes.map(node => node.rect.top));
                const bottom = Math.max(...nodes.map(node => node.rect.bottom));
                return {
                    zoom: Number(document.querySelector('#zoom-label').textContent.replace('%', '')),
                    nodes,
                    portNames: [...document.querySelectorAll('.port.input .port-name')].map(name => ({
                        text: name.textContent,
                        width: name.clientWidth,
                        contentWidth: name.scrollWidth,
                    })),
                    fit: {width: (right - left) / canvas.width, height: (bottom - top) / canvas.height},
                    contained: nodes.every(node => node.rect.left >= canvas.left - 1
                        && node.rect.right <= canvas.right + 1
                        && node.rect.top >= canvas.top - 1
                        && node.rect.bottom <= canvas.bottom + 1),
                    wireCount: curves.length,
                    crossings: [...new Set(crossings.map(pair => pair.join(':')))],
                };
            }""")
            assert metrics["wireCount"] == 3, metrics
            assert metrics["contained"], metrics
            assert metrics["zoom"] >= 75, metrics
            assert metrics["fit"]["height"] >= .75, metrics
            assert metrics["fit"]["width"] >= .5, metrics
            assert all(item["width"] == item["contentWidth"] for item in metrics["portNames"]), metrics
            assert not metrics["crossings"], metrics
            assert not errors, errors
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
