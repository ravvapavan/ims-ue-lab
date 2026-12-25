"""Playwright coverage for an idle phase 10 four-UE fixture."""

import os
from playwright.sync_api import sync_playwright, expect


def click(panel, name):
    panel.get_by_role("button", name=name, exact=True).click()


def state(panel, text):
    expect(panel.locator("strong")).to_have_text(text)


def dial(panel, number):
    panel.locator(":scope > .dial input").fill(number)
    click(panel, "Call " + number)


with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_PATH"), headless=True
    )
    page = browser.new_page()
    page.on("pageerror", lambda e: print(e))
    page.set_default_timeout(9000)
    page.goto(os.getenv("LAB_URL", "http://127.0.0.1:8092/"))
    a, b, c, d = [page.locator("main section").nth(i) for i in range(4)]
    dial(a, "10002")
    click(b, "Answer")
    state(a, "Connected")
    click(a, "Hold")
    state(b, "Held by peer")
    click(a, "Resume")
    state(b, "Connected")
    dial(c, "10001")
    expect(a.locator(".other-line")).to_contain_text("10003")
    click(a, "Reject waiting")
    state(c, "Idle")
    dial(c, "10001")
    click(a, "Hold & answer")
    state(c, "Connected")
    state(b, "Held by peer")
    click(a, "Swap calls")
    state(b, "Connected")
    state(c, "Held by peer")
    click(a, "End held call")
    state(c, "Idle")
    for attempt in range(2):
        a.get_by_text("Add call", exact=True).click()
        a.locator(".second-line input").fill("10004")
        click(a, "Start second call")
        state(d, "Incoming")
        if not attempt:
            click(a, "Cancel call")
            state(d, "Idle")
        else:
            click(d, "Answer")
            state(d, "Connected")
            click(a, "End call")
            state(d, "Idle")
        state(b, "Connected")
        state(a, "Connected")
    click(b, "End call")
    state(a, "Idle")
    print("PASS browser hold, resume, waiting, swap, end held, cancel and second call")
    browser.close()
