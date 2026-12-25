"""Optional Playwright test for the default four-account lab."""

import os
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_PATH"), headless=True
    )
    page = browser.new_page()
    page.set_default_timeout(8000)
    page.goto(os.getenv("LAB_URL", "http://127.0.0.1:8092/"))
    panels = page.locator("main section")
    expect(panels).to_have_count(4)
    a, b, c, d = [panels.nth(i) for i in range(4)]
    for caller, callee, destination in ((c, b, "10002"), (a, d, "10004")):
        caller.locator(":scope > .dial input").fill(destination)
        caller.get_by_role("button", name="Call " + destination, exact=True).click()
        callee.get_by_text("Answer", exact=True).click()
        expect(caller.locator("strong")).to_have_text("Connected")
        expect(caller.locator(".phase")).to_contain_text(destination)
    b.get_by_text("End call", exact=True).click()
    expect(c.locator("strong")).to_have_text("Idle")
    expect(a.locator("strong")).to_have_text("Connected")
    d.get_by_text("End call", exact=True).click()
    expect(a.locator("strong")).to_have_text("Idle")
    a.locator(":scope > .dial input").fill("+12025550123")
    call = a.get_by_role("button", name="Call +12025550123", exact=True)
    if "Registered" in a.locator(".reg").inner_text():
        await_response = page.expect_response(
            lambda response: response.url.endswith("/api/10001/call")
        )
        with await_response as received:
            call.click()
        assert received.value.ok
        expect(a.locator("pre")).to_contain_text(
            "INVITE sip:+12025550123@ims.lab.invalid"
        )
        expect(a.locator("pre")).to_contain_text("404 Not Found")
    else:
        expect(call).to_be_disabled()
    page.get_by_role("button", name="Network & accounts", exact=True).click()
    expect(page.locator("#fields fieldset")).to_have_count(5)
    print("PASS four panels, editable destinations and simultaneous calls")
    browser.close()
