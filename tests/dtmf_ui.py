"""Optional Playwright check against an idle local direct pair."""

import os
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_PATH"), headless=True
    )
    page = browser.new_page()
    page.set_default_timeout(8000)
    page.goto(os.getenv("LAB_URL", "http://127.0.0.1:8092/"))
    a, b = [page.locator("section").nth(i) for i in range(2)]
    a.get_by_text("Call 10002", exact=True).click()
    b.get_by_text("Answer", exact=True).click()
    try:
        for panel in (a, b):
            panel.get_by_text("DTMF keypad").click()
        a.locator(".tones input").fill("115#")
        a.locator(".tones form button").click()
        b.get_by_role("button", name="*", exact=True).click()
        expect(a.locator(".tones output")).to_have_text("*")
        expect(b.locator(".tones output")).to_have_text("115#")
    finally:
        b.get_by_text("End call", exact=True).click()
    expect(a.locator(".tones")).to_be_hidden()
    print("PASS UI keypad and sequence")
    browser.close()
