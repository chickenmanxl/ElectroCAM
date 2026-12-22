"""Run against a local Compose instance with Playwright and Chrome installed."""
import csv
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
    page.click("#showStatus")
    assert "Input triangles" in page.inner_text("#modelStats")
    page.click("#show3d")
    assert "Ø2 × 4 mm cylinder" in page.inner_text("#models")
    assert page.input_value("#segmentLength") == "1"
    page.fill("#segmentLength", "0.1")
    page.select_option("#threads", "1")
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
    page.fill("#filmSpread", "0.3")
    assert "2.5 mm" in page.inner_text("#wetExtent")
    page.click('[data-tab="program"]')
    page.fill("#code", "G1 X-3.3 F10")
    page.click("#preview")
    page.get_by_text("Preview ready", exact=True).wait_for()
    assert page.locator("#voxelToggle").get_attribute("aria-pressed") == "true"
    page.click("#voxelToggle")
    assert "Original stock" in page.inner_text("#scopeStatus")
    page.click("#voxelToggle")
    page.click("#showStatus")
    page.click("#run")
    page.get_by_text("Simulation complete", exact=True).wait_for(timeout=90000)
    assert float(page.locator("#volume").inner_text()) > 0
    page.locator("#phase").filter(has_text="Run finished").wait_for()
    assert "OpenMP" in page.inner_text("#engine")
    assert "MiB" in page.inner_text("#peakRam")
    assert page.inner_text("#percent") == "100%"
    assert "215,784" in page.inner_text("#modelStats")
    with page.expect_download() as log:
        page.click("#logDownload")
    text = log.value.path().read_text()
    assert text.index("segment 1") < text.index("segment 2") < text.rindex("Run finished")
    assert "CG iterations" in text and "swept gap" in text and "film radius 2.5" in text
    assert "mm³ this segment" in text and "mm³ total" in text
    assert "jet center X-3.500" in text and "jet center X-3.400" in text
    page.click("#expandLog")
    page.wait_for_function("() => {const e=document.querySelector('#events');return e.scrollHeight-e.clientHeight-e.scrollTop<2}")
    page.locator("#events").press("Home")
    page.wait_for_function("document.querySelector('#followLog').getAttribute('aria-pressed')==='false'")
    page.click("#followLog")
    page.click("#expandLog")
    page.click("#show3d")
    page.locator("#slider").evaluate("el => {el.value=1; el.dispatchEvent(new Event('input'))}")
    assert "Stock at segment 1" in page.inner_text("#scopeStatus")
    page.locator("#slider").evaluate("el => {el.value=el.max; el.dispatchEvent(new Event('input'))}")
    assert "Full workpiece" in page.inner_text("#scopeStatus")
    page.click("#export")
    with page.expect_download() as event:
        page.click("#stl")
    assert event.value.path().stat().st_size > 84
    assert not errors, errors
    # Import a posted milling file. Test the actual saved Klipper files without
    # sending any command to hardware.
    page.set_input_files("#codeFile", {
        "name":"short.nc", "mimeType":"text/plain",
        "buffer":b"%\nT1 M6\nG90 G21 G54\nS1000 M3\nG0 Z1.3\nG1 Z1.1 F10\nG4 P.1\nG0 Z1.3\nM5\nM30\n%"
    })
    page.wait_for_function("document.querySelector('#code').value.includes('T1 M6')")
    page.click("#run")
    page.get_by_text("Simulation complete", exact=True).wait_for(timeout=90000)
    assert "G54" in page.locator("#report").inner_text()
    page.click("#export")
    page.click("#openPost")
    page.locator("#offset input").first.fill("10")
    summary = page.locator("#postSummary").inner_text()
    assert summary.splitlines()[0].split() == ["Start", "X6.5", "Y-1.5", "Z1.2"], summary
    page.check("#checkLimits")
    assert page.locator("#downloadPost").is_disabled()
    page.uncheck("#checkLimits")
    with page.expect_download() as dry:
        page.click("#downloadPost")
    assert dry.value.suggested_filename.endswith("motion-only.gcode")
    text = dry.value.path().read_text()
    assert "G4 P100" in text and "G1 X6.5" in text and " F300" in text
    assert all(line.startswith((";", "G1 ", "G4 ", "M400", "G90")) for line in text.splitlines())
    page.select_option("#switching", "macros")
    with page.expect_download() as active:
        page.click("#downloadPost")
    text = active.value.path().read_text()
    assert "M400\nECM_ON\nG90\nG1" in text and "M400\nECM_OFF\nG90\nG4 P100" in text
    page.select_option("#switching", "dual")
    page.fill("#pump", "ecm_enable")
    assert page.locator("#downloadPost").is_disabled()
    page.fill("#pump", "ecm_pump")
    page.fill("#prime", "1.25")
    page.fill("#flush", "3")
    with page.expect_download() as dual:
        page.click("#downloadPost")
    text = dual.value.path().read_text()
    assert "SET_PIN PIN=ecm_pump VALUE=1\nG4 P1250" in text
    assert "SET_PIN PIN=ecm_enable VALUE=1" in text
    assert "SET_PIN PIN=ecm_enable VALUE=0\nG4 P3000\nM400\nSET_PIN PIN=ecm_pump VALUE=0" in text
    page.click("#closePost")

    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#edgeExample")
    page.wait_for_function("document.querySelector('#edgeSide').value==='inside'")
    assert page.locator("#switching").input_value() == "dry"
    page.click("#preview")
    page.get_by_text("Preview ready", exact=True).wait_for()
    assert "XY offset 1.1 mm" in page.locator("#report").inner_text()
    assert page.locator("#edgeKey").is_visible()
    page.select_option("#calibration", "side_overcut")
    assert not page.locator("#measurement").input_value()
    page.fill("#measurement", "0.10")
    page.select_option("#edgeSide", "wall_left")
    assert "tool right" in page.inner_text("#edgeSummary")
    page.fill("#code", "G0 Y-0.4\nG1 X-3.25 F10\nG0 Z1.4")
    page.click("#run")
    page.get_by_text("Simulation complete", exact=True).wait_for(timeout=90000)
    assert "First wall point · X-3.5 Y-0.4" in page.inner_text("#report")
    assert "Tool center at entry · X-3.5 Y-1.5" in page.inner_text("#report")
    page.click("#postSetup")
    text = page.locator("#klipperPreview").input_value()
    assert "X6.75 Y-1.5 Z1.4" in text and "SET_PIN" not in text, text
    page.click("#closePost")
    assert not errors, errors
    # Return to the default material and pitch to exercise the shipped sample.
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#reset")
    page.get_by_text("Preview ready", exact=True).wait_for()
    page.click('[data-tab="program"]')
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#fieldExample")
    page.wait_for_function("document.querySelector('#autoZ').checked")
    assert page.is_checked("#variableOvercut")
    assert page.input_value("#zGoal") == "floor"
    page.select_option("#zGoal","through")
    page.click("#preview")
    page.locator("#report").filter(has_text="Automatic Z · Through cut").wait_for()
    page.select_option("#zGoal","floor")
    page.fill("#correctionLimit", "0")
    page.click("#preview")
    assert "positive correction" in page.locator("#message").inner_text()
    page.fill("#correctionLimit", "0.25")
    page.fill("#initialZLift", "0.95")
    page.click("#preview")
    page.get_by_text("Preview ready", exact=True).wait_for()
    assert "Starting Z lift 0.95 mm" in page.inner_text("#report")
    page.fill("#initialZLift", "")
    page.click("#preview")
    page.get_by_text("Preview ready", exact=True).wait_for()
    assert "Starting Z lift 0.8 mm" in page.locator("#report").inner_text()
    page.click("#run")
    page.get_by_text("Simulation complete", exact=True).wait_for(timeout=150000)
    assert "Max floor error" in page.locator("#report").inner_text()
    page.click("#showStatus")
    assert "Pass 2 of 2" in page.inner_text("#pathInfo")
    assert "Measuring dissolution" in page.inner_text("#events")
    page.click("#show3d")
    assert page.is_visible("#pilotKey")
    page.click("#export")
    with page.expect_download() as trace:
        page.click("#csv")
    steps = list(csv.DictReader(trace.value.path().read_text().splitlines()))
    assert any(abs(float(r["delta_y_mm"])) > .01 for r in steps)
    assert any(float(r["z_lift_mm"]) > .1 for r in steps)
    page.click("#postSetup")
    assert page.locator("#switching").input_value() == "dry"
    text = page.locator("#klipperPreview").input_value()
    assert "Z-0.15" not in text and "SET_PIN" not in text
    assert not errors, errors
    page.click("#closePost")
    page.select_option("#zGoal","through")
    page.click("#run")
    page.get_by_text("Through cut incomplete · metal remains", exact=True).wait_for(timeout=150000)
    assert "max remaining" in page.inner_text("#report")
    assert "checked stations open" in page.inner_text("#events")
    assert not errors, errors
    browser.close()
