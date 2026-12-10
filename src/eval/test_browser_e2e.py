"""End-to-end Playwright browser tests for the PackSafe Relate WASM workbench."""

from __future__ import annotations

import functools
import html as html_lib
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
    executable = os.environ.get("PACKSAFE_CHROMIUM_BIN")
    if executable:
        return pw.chromium.launch(headless=True, executable_path=executable)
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
            page.set_default_timeout(60000)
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
                    return el && /^\\d+$/.test(el.textContent.trim()) && Number(el.textContent.trim()) > 0;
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

            # 1a. Verify bounded solver preview (without mutation) and recheck_baggage toggle diff
            preview_note = page.locator("#autofix-preview-note")
            assert preview_note.is_visible(), "Solver preview note should be visible before Auto-Fix"
            preview_txt = preview_note.inner_text()
            assert "Fix preview" in preview_txt
            assert "rolled back, nothing changed" in preview_txt

            recheck_btn = page.locator("#btn-toggle-recheck-1")
            assert recheck_btn.is_visible(), "Transit recheck_baggage toggle should be visible on PEK->SIN->LHR"
            recheck_btn.click()
            page.wait_for_timeout(200)
            diff_pill = page.locator("#transit-recheck-diff")
            assert diff_pill.is_visible()
            assert "recheck_baggage=false" in diff_pill.inner_text()
            # Toggle back to true before Auto-Fix
            page.locator("#btn-toggle-recheck-1").click()
            page.wait_for_timeout(200)

            # 1b. Click a decision row -> verify "How This Decision Was Reached" & Copy to Cypher Console
            first_row = page.locator(".decision-row__top").first
            assert first_row.is_visible()
            first_row.click()
            page.wait_for_timeout(150)
            mini_chain = page.locator("#inline-mini-chain")
            assert mini_chain.is_visible()
            assert "how this decision was reached" in mini_chain.inner_text().lower()
            copy_btn = page.locator("#btn-copy-trace-cypher")
            if copy_btn.count() > 0 and copy_btn.is_visible():
                copy_btn.click()
                page.wait_for_timeout(150)
                assert not page.locator("#panel-console").is_hidden(), "Copy to Cypher Console should switch to Console tab"
                assert "MATCH" in page.input_value("#cypher-input")
                page.click("#nav-compliance")
                page.wait_for_timeout(150)

            # 1c. Lock Preview -> modify bag in Step 2 -> click Auto-Fix -> verify Stale Plan Refused & Re-Preview
            page.click("#btn-lock-preview")
            page.wait_for_timeout(150)
            page.click('button.stepper-step[data-step="2"]')
            page.fill("#add-item-filter", "power_bank_10000")
            page.wait_for_timeout(150)
            page.click("#btn-add-item")
            page.wait_for_timeout(250)
            page.click('button.stepper-step[data-step="1"]')
            page.wait_for_timeout(150)
            stub_autofix = page.locator("#stub-autofix-btn")
            assert stub_autofix.is_visible(), "Desktop Auto-Fix CTA should be visible on demo trip"
            stub_autofix.click()
            page.wait_for_timeout(200)
            stale_banner = page.locator("#autofix-diff-banner")
            assert stale_banner.is_visible()
            assert "Stale Plan Refused" in stale_banner.inner_text()
            assert "power_bank_10000" in stale_banner.inner_text()
            page.click("#btn-repreview-stale")
            page.wait_for_timeout(250)

            # 2. Click desktop Auto-Fix (#stub-autofix-btn) and verify Step 2 auto-switch & highlight
            assert stub_autofix.is_visible(), "Desktop Auto-Fix CTA should be visible after re-preview"
            stub_autofix.click()
            page.wait_for_timeout(300)
            after_title = page.inner_text("#hero-status-title")
            assert after_title.strip() != ""
            assert not page.locator("#section-split-pack").is_hidden(), "Auto-Fix should switch to Step 2"
            assert page.locator(".bag-item.is-just-detached").count() >= 1, "Moved/split unit should be highlighted"

            # 2a. Verify drop-mode Auto-Fix label & diff banner rendering (no '-> undefined')
            page.fill("#add-item-filter", "power_bank_120wh")
            page.wait_for_timeout(200)
            page.fill("#add-item-val", "250")
            page.click("#btn-add-item")
            page.wait_for_timeout(300)
            assert stub_autofix.is_visible()
            assert "Drop" in stub_autofix.inner_text()
            stub_autofix.click()
            page.wait_for_timeout(300)
            diff_text = page.inner_text("#autofix-diff-banner")
            assert "Drop " in diff_text and "undefined" not in diff_text

            # 2b. Verify the demo trip date remains selected after Auto-Fix.
            trip_date_input = page.locator("#input-trip-date")
            assert trip_date_input.is_visible()
            assert trip_date_input.input_value() == "2026-12-10"
            trip_date_input.fill("2026-12-15")
            trip_date_input.dispatch_event("change")
            page.wait_for_timeout(150)

            # 2c. Verify Printable Checklist export triggers download & contains all 4 sections + replay command
            with page.expect_download() as dl_info:
                page.click("#btn-export-checklist")
            download = dl_info.value
            assert download.suggested_filename == "packsafe-packing-checklist.html"
            dl_path = download.path()
            if dl_path:
                dl_html = Path(dl_path).read_text(encoding="utf-8")
                assert "1. Immediate Re-Pack Actions" in dl_html
                assert "2. Pre-Departure Approvals" in dl_html
                assert "3. Official Portal Verifications" in dl_html
                assert "4. Anonymous Replay Bundle" in dl_html
                assert "src.cli replay" in dl_html

            # 3. Toggle What-If unverified checkbox & check Step 3 Agent/MCP Trace
            whatif = page.locator("#toggle-whatif-unverified")
            whatif.check()
            page.wait_for_timeout(200)
            whatif.uncheck()

            page.click("#btn-jump-mcp-trace")
            assert page.locator("#mcp-trace-panel[open]").count() == 1
            mcp_trace_text = page.inner_text("#mcp-trace-body")
            assert "check_itinerary_compliance(compact=true)" in mcp_trace_text
            assert "verify_agent_claims" in mcp_trace_text

            # 3a. Simulate Unverified Rumor and verify "Preview in What-If Mode" bridge button
            page.click("#btn-preset-unverified")
            page.wait_for_timeout(250)
            preview_whatif_btn = page.locator("#evidence-result button")
            assert preview_whatif_btn.count() == 1
            assert "What-If" in preview_whatif_btn.inner_text()
            preview_whatif_btn.click()
            page.wait_for_timeout(250)
            assert whatif.is_checked()
            assert not page.locator("#section-verdict").is_hidden()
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

            # Switch to Step 2 (Pack & Fix), filter catalog items (including fulltext alias), and add one to the bag
            page.click('button.stepper-step[data-step="2"]')
            page.fill("#add-item-filter", "uav")
            page.wait_for_timeout(200)
            assert not page.locator("#add-item-spec-preview").is_hidden()
            page.fill("#add-item-filter", "drone")
            page.wait_for_timeout(200)
            page.click("#btn-add-item")
            page.wait_for_timeout(300)
            assert page.inner_text("#hero-status-title").strip() != ""

            # 3c. Exercise Graph Scenarios (INCOMPATIBLE_WITH & REQUIRES) + Drop mode rendering
            page.click("#btn-scenario-incompatible")
            page.wait_for_timeout(250)
            assert "INCOMPATIBLE_WITH" in page.inner_text("#split-pack-result")
            assert "not an official prohibition" in page.inner_text("#split-pack-result")
            page.click("#btn-scenario-requires")
            page.wait_for_timeout(250)
            assert "REQUIRES" in page.inner_text("#split-pack-result")

            # The judge-facing presets must actually select the newly created trip.
            for button, expected, date in (
                ("#btn-scenario-incident", "Incident-Inspired", "2026-05-19"),
                ("#btn-scenario-hsa-transit", "SG HSA", "2026-12-09"),
                ("#btn-scenario-sq-pb", "Power Bank Snapshot", "2026-12-10"),
            ):
                page.click(button)
                assert page.locator("#split-pack-error").inner_text().strip() == ""
                assert expected in page.locator("#select-itinerary option:checked").inner_text()
                assert page.locator("#input-trip-date").input_value() == date
                assert not page.locator("#scenario-notice-banner").is_hidden()
                if button == "#btn-scenario-incident":
                    notice = page.locator("#scenario-notice-banner")
                    assert "Capacity was not reported" in notice.inner_text()
                    assert "assumes the 11 May policy snapshot remained unchanged" in notice.inner_text()
                    assert notice.get_by_role("link", name="Incident report").count() == 1
                    assert notice.get_by_role("link", name="11 May easyJet snapshot").count() == 1
                    assert notice.get_by_role("link", name="UK CAA policy context").count() == 1
                    page.click('button.stepper-step[data-step="1"]')
                    page.locator(".decision-row__top").first.click()
                    assert "evidence effective date: unknown" in page.locator("#inline-mini-chain").inner_text().lower()
                    page.locator("#stub-autofix-btn").click()
                    assert "VERIFY PORTAL" in page.locator("#autofix-diff-banner").inner_text()
                    preview = page.locator("#autofix-preview-note").inner_text()
                    assert "Removing an item would clear the modeled flags" in preview
                    assert "current result is VERIFY PORTAL" in preview
                    assert "All flagged violations resolved" not in preview
                    page.click('button.stepper-step[data-step="2"]')
                if button == "#btn-scenario-hsa-transit":
                    entry = page.locator("#btn-toggle-medication-entry-1")
                    assert "No" in entry.inner_text()
                    entry.click()
                    assert "Yes" in page.locator("#btn-toggle-medication-entry-1").inner_text()
                    # The retained HSA snapshot does not establish its start date.
                    route = page.locator("#route-map-wrap").inner_text()
                    assert "LANDSIDE" in route and "HOLD HIGHEST" in route
                    page.locator("#btn-toggle-medication-entry-1").click()
                    assert "No" in page.locator("#btn-toggle-medication-entry-1").inner_text()

            page.click("#btn-scenario-lhr-liquid")
            assert "Heathrow liquid screening" in page.locator("#select-itinerary option:checked").inner_text()
            assert "No Flags in Modeled Checks" in page.locator("#hero-status-title").inner_text()
            assert "T3" in page.locator("#scenario-notice-banner").inner_text()
            page.click("#btn-toggle-lhr-terminal")
            assert "Verify Official Portal" in page.locator("#hero-status-title").inner_text()
            assert "T4" in page.locator("#scenario-notice-banner").inner_text()
            page.click("#btn-toggle-lhr-terminal")
            assert "No Flags in Modeled Checks" in page.locator("#hero-status-title").inner_text()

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


def test_browser_custom_trip_terminal_and_container_facts(web_base_url: str) -> None:
    """Verify ordinary user can input origin_terminal, container_capacity_ml, and liquid facts and export them."""
    with playwright.sync_playwright() as pw:
        browser = _launch_chromium(pw)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.set_default_timeout(60000)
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
                    return el && /^\\d+$/.test(el.textContent.trim()) && Number(el.textContent.trim()) > 0;
                }""",
                timeout=30000,
            )

            # Open Custom Trip Builder and set Leg 1 to LHR T3 -> JFK (BA), removing extra leg if needed
            page.click("#btn-toggle-trip-builder")
            page.wait_for_selector("#custom-trip-panel:not([hidden])")
            remove_btns = page.locator("#custom-legs-list button:has-text('Remove')")
            while remove_btns.count() > 0:
                remove_btns.first.click()
                page.wait_for_timeout(100)
            leg_row = page.locator("#custom-legs-list .custom-leg-row").first
            selects = leg_row.locator("select")
            selects.nth(0).select_option("LHR")
            selects.nth(1).select_option("JFK")
            selects.nth(2).select_option("BA")
            leg_row.locator(".custom-leg-terminal").fill("3")
            page.click("#btn-create-custom-trip")
            page.wait_for_timeout(300)

            # Go to Step 2 and add a shampoo item with explicit container capacity (120 ml) != content (100 ml)
            page.click('button.stepper-step[data-step="2"]')
            page.fill("#add-item-filter", "shampoo_120ml")
            page.wait_for_timeout(150)
            page.fill("#add-item-val", "100")
            page.click("#add-item-facts-disclosure summary")
            page.fill("#add-item-capacity-ml", "120")
            page.select_option("#add-item-liquid-profile", "ordinary_shampoo_nonhazardous")
            page.select_option("#add-item-liquid-container", "nonmetal_noninsulated")
            page.click("#btn-add-item")
            page.wait_for_timeout(300)

            inv_text = page.locator("#bag-columns-wrap").inner_text()
            assert "120 ml cap" in inv_text
            assert "Ordinary Shampoo Nonhazardous" in inv_text
            assert "Nonmetal Noninsulated" in inv_text

            # Export Printable Checklist and inspect downloaded HTML & replayBundle
            page.click('button.stepper-step[data-step="1"]')
            with page.expect_download() as dl_info:
                page.click("#btn-export-checklist")
            dl_path = dl_info.value.path()
            exported_html = html_lib.unescape(Path(dl_path).read_text(encoding="utf-8"))
            assert '"origin_terminal": "3"' in exported_html
            assert '"liquid_capacity_ml": 120' in exported_html
            assert '"liquid_profile": "ordinary_shampoo_nonhazardous"' in exported_html
            assert '"liquid_container_type": "nonmetal_noninsulated"' in exported_html
            assert "120 ml cap" in exported_html
            assert "CLEARED" not in exported_html

            assert console_errors == [], f"Console errors: {console_errors}"
            assert page_errors == [], f"Page errors: {page_errors}"
            context.close()
        finally:
            browser.close()
