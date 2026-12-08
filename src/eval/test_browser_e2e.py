"""End-to-end Playwright browser tests for the PackSafe Relate WASM workbench."""

from __future__ import annotations

import functools
import http.server
import os
import socketserver
import threading
from pathlib import Path
from typing import Iterator

import pytest

playwright = pytest.importorskip("playwright.sync_api")

REPO_ROOT = Path(__file__).resolve().parents[2]


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".cypher": "text/plain",
        ".json": "application/json",
    }

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture(scope="module")
def web_base_url() -> Iterator[str]:
    handler = functools.partial(_QuietHandler, directory=str(REPO_ROOT))
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            httpd.shutdown()


def _launch_chromium(pw):
    try:
        return pw.chromium.launch(headless=True)
    except Exception:
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            ms_pw = Path(local_app) / "ms-playwright"
            for pat in (
                "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe",
                "chromium-*/chrome-win64/chrome.exe",
            ):
                matches = sorted(ms_pw.glob(pat))
                if matches:
                    return pw.chromium.launch(headless=True, executable_path=str(matches[-1]))
        pytest.skip("Playwright Chromium browser binary is not installed")


def test_browser_wasm_hydration_and_interactive_flows(web_base_url: str) -> None:
    """Verify real browser Relate WASM hydration, Auto-Fix, What-If, tabs, and Cypher Console."""
    with playwright.sync_playwright() as pw:
        browser = _launch_chromium(pw)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"{web_base_url}/web/", wait_until="networkidle")
            page.wait_for_function(
                """() => {
                    const el = document.getElementById('stat-nodes');
                    return el && /^\\d+$/.test(el.textContent.trim()) && Number(el.textContent.trim()) > 6000;
                }""",
                timeout=30000,
            )

            # 1. Compliance verdict should hydrate from demo cartridge
            page.wait_for_function(
                """() => {
                    const t = document.getElementById('hero-status-title')?.textContent || '';
                    return t.length > 0 && !t.includes('Evaluating');
                }""",
                timeout=15000,
            )
            before_title = page.inner_text("#hero-status-title")
            assert before_title.strip() != ""

            # 2. If Auto-Fix is available on the demo trip, click it and verify state updates
            auto_fix_btn = page.locator("#btn-auto-fix")
            if auto_fix_btn.is_visible():
                auto_fix_btn.click()
                page.wait_for_timeout(300)
                after_title = page.inner_text("#hero-status-title")
                assert after_title.strip() != ""

            # 3. Toggle What-If unverified checkbox
            whatif = page.locator("#toggle-whatif-unverified")
            whatif.check()
            page.wait_for_timeout(200)
            whatif.uncheck()

            # 3b. Exercise Custom Trip Builder (PEK -> FRA -> JFK EU preset) and Add Item form
            page.click("#btn-toggle-trip-builder")
            assert not page.locator("#custom-trip-panel").is_hidden()
            page.click("#btn-preset-eu-trip")
            page.click("#btn-create-custom-trip")
            page.wait_for_function(
                """() => {
                    const t = document.getElementById('hero-status-title')?.textContent || '';
                    return t.length > 0 && !t.includes('Evaluating');
                }""",
                timeout=15000,
            )

            # Switch to Step 2 (Pack & Fix), filter catalog items, and add one to the bag
            page.click('button.stepper-step[data-step="2"]')
            page.fill("#add-item-filter", "drone")
            page.wait_for_timeout(150)
            page.click("#btn-add-item")
            page.wait_for_timeout(300)
            assert page.inner_text("#hero-status-title").strip() != ""

            # 4. Switch to Graph Explorer tab
            page.click("#nav-graph")
            assert not page.locator("#panel-graph").is_hidden()

            # 5. Switch to Cypher Console tab and execute a real Cypher query against WASM
            page.click("#nav-console")
            assert not page.locator("#panel-console").is_hidden()
            page.fill("#cypher-input", "MATCH (n:Item) RETURN count(n) AS item_count")
            page.click("#btn-run-query")
            page.wait_for_function(
                """() => {
                    const badge = document.getElementById('row-count-badge')?.textContent || '';
                    return badge.includes('1 row');
                }""",
                timeout=10000,
            )

            # 6. Check mobile viewport has no horizontal overflow
            page.set_viewport_size({"width": 390, "height": 844})
            page.click("#nav-compliance")
            overflow = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.innerWidth"
            )
            assert not overflow, "Mobile 390x844 horizontal overflow detected"

            assert console_errors == [], f"Console errors: {console_errors}"
            assert page_errors == [], f"Page errors: {page_errors}"
            context.close()
        finally:
            browser.close()
