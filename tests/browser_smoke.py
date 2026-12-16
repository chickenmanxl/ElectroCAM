"""Run against a local Compose instance with Playwright and Chrome installed."""
import shutil
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which("google-chrome"),
                                args=["--enable-unsafe-swiftshader"])
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:8080")
    page.get_by_text("Preview ready", exact=True).wait_for()
    page.select_option("#scope", "window")
    page.locator("#grid input").first.fill("0.1")
    page.click('[data-tab="process"]')
    page.select_option("#solution", label="NaNO₃ · 10 wt%")
    assert page.locator("#wet input").first.input_value() == "8.26"
    page.select_option("#metal", label="Copper · Cu(II)")
    assert page.locator("#material input").first.input_value() == "63.546"
    page.locator("#material input").first.fill("63.5")
    assert page.locator("#metal").input_value() == ""
    page.select_option("#domain", "jet")
    page.click('[data-tab="program"]')
    page.fill("#code", "G1 X-3.3 F10")
    page.click("#preview")
    page.get_by_text("Preview ready", exact=True).wait_for()
    assert page.locator("#voxelToggle").get_attribute("aria-pressed") == "true"
    page.click("#voxelToggle")
    page.click("#voxelToggle")
    page.click("#run")
    page.get_by_text("Simulation complete", exact=True).wait_for(timeout=90000)
    assert float(page.locator("#volume").inner_text()) > 0
    page.click("#export")
    with page.expect_download() as event:
        page.click("#stl")
    assert event.value.path().stat().st_size > 84
    assert not errors, errors
    browser.close()
