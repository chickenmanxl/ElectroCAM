"""Run 'save', recreate the Compose container, then run 'load' in a new browser."""
import re
import shutil
import sys
from playwright.sync_api import sync_playwright

OBJ = b"""v -6 -4 -2
v 6 -4 -2
v 6 4 -2
v -6 4 -2
v -6 -4 0
v 6 -4 0
v 6 4 0
v -6 4 0
f 4 3 2 1
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
"""
CODE = "G21 G90\nM3\nG1 X-3.25 F10\nM5"


def saved(page, name):
    page.fill("#recordName", name)
    page.click("#saveRecord")
    page.wait_for_function("document.querySelector('#libraryStatus').textContent.startsWith('Saved “')",
                           timeout=8000)


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which("google-chrome"),
                                args=["--enable-unsafe-swiftshader"])
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda d: d.accept())
    page.goto("http://127.0.0.1:8080/")
    ready = page.get_by_text("Preview ready", exact=True)
    ready.wait_for()
    if sys.argv[1] == "save":
        page.click("#hostSettings")
        page.fill('#hostFields [name="segments"]', "6543")
        page.fill('#hostFields [name="threads"]', "1")
        page.click("#hostSave")
        page.locator("#hostMessage").filter(has_text="Saved on").wait_for()
        page.click("#hostClose")
        assert "up to 1" in page.inner_text("#threads")
        page.locator("#models input").first.set_input_files(
            {"name":"coupon.obj", "mimeType":"text/plain", "buffer":OBJ})
        page.click('[data-tab="process"]')
        page.select_option("#domain","jet")
        page.locator("#wet input").nth(1).fill("11")
        page.click('[data-tab="program"]')
        page.fill("#code",CODE)
        page.click("#run")
        page.get_by_text("Simulation complete", exact=True).wait_for()
        page.click("#postSetup")
        page.select_option("#switching","dual")
        page.fill("#pump","flow_control")
        page.fill("#prime","4.25")
        page.click("#closePost")
        page.click("#projects")
        page.locator("#includeResult").wait_for()
        assert page.is_checked("#includeResult")
        saved(page, "Coupon project")
        page.click('[data-kind="settings"]')
        page.check("#startup")
        saved(page,"Jet setup")
        page.click('[data-kind="calibration"]')
        page.set_input_files("#couponFile",{"name":"width.csv","mimeType":"text/csv",
            "buffer":b"tip_diameter_mm,slot_width_mm\n1.9,2.18\n1.9,2.22\n"})
        page.locator('#fitSummary').filter(has_text="0.1500 mm").wait_for()
        saved(page,"Calibrated jet")
    else:
        page.click('[data-tab="process"]')
        page.click("#hostSettings")
        page.wait_for_function("!document.querySelector('#hostSave').disabled")
        assert page.input_value('#hostFields [name="segments"]') == "6543"
        page.click("#hostRestore")
        page.click("#hostSave")
        page.locator("#hostMessage").filter(has_text="Saved on").wait_for()
        page.click("#hostClose")
        assert page.input_value("#domain") == "jet"
        assert page.locator("#wet input").nth(1).input_value() == "11"
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        page.click("#projects")
        page.get_by_role("button",name="Open",exact=True).click()
        page.get_by_text("Saved simulation",exact=True).wait_for()
        assert not any(url.endswith("/api/run") for url in requests)
        assert any("/result?" in url for url in requests)
        assert "coupon.obj" in page.locator("#models").text_content()
        assert page.input_value("#code") == CODE
        assert float(page.inner_text("#volume")) > 0
        assert page.is_enabled("#play")
        page.click("#showStatus")
        page.locator("#phase").filter(has_text="Recorded · Run finished").wait_for()
        assert "MiB" in page.inner_text("#peakRam")
        assert "6,543" in page.inner_text("#solverStats")
        page.click("#show3d")
        page.click("#export")
        with page.expect_download() as mesh:
            page.click("#stl")
        assert mesh.value.path().stat().st_size > 84
        page.click('[data-tab="program"]')
        page.click("#postSetup")
        assert page.input_value("#switching")=="dry"
        assert page.input_value("#pump")=="flow_control"
        assert page.input_value("#prime")=="4.25"
        assert "SET_PIN" not in page.input_value("#klipperPreview")
        page.click("#closePost")
        page.click("#projects")
        page.click('[data-kind="calibration"]')
        page.locator("#records button").filter(has_text=re.compile("^Apply$")).click()
        ready.wait_for()
        assert page.input_value("#measurement")=="2.2"
        assert page.input_value("#tipDiameter")=="1.9"
        assert page.input_value("#edgeSide")=="off"
        assert page.is_disabled("#export")
    assert not errors,errors
    browser.close()
