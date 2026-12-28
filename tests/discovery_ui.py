"""Dashboard remains usable if /ues fails and IMS registration is unavailable."""
import os
from playwright.sync_api import sync_playwright, expect


def failed_registration(route):
    data = route.fetch().json()
    data["network"].update(mode="ims", registration="Failed", expires=0,
                           proxy="192.0.2.10:5060")
    route.fulfill(json=data)


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    page = browser.new_page()
    url = os.environ["LAB_URL"]
    count = len(page.request.get(url + "ues").json())
    page.route("**/api/*/status", failed_registration)
    for case in ("404", "offline"):
        page.route("**/ues", lambda r: r.fulfill(status=404) if case == "404" else r.abort())
        page.goto(url)
        panels = page.locator("main section")
        expect(panels).to_have_count(count)
        expect(page.locator("#error")).to_contain_text("Showing UEs from /settings")
        for panel in panels.all():
            expect(panel.locator(".reg")).to_contain_text("Failed")
            expect(panel.get_by_role("button", name="Register", exact=True)).to_be_enabled()
            expect(panel.locator("nav button").filter(has_text="Call ")).to_be_disabled()
        page.unroute("**/ues")
    browser.close()
