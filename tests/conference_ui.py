"""Validate the host and guest controls on an idle four-account dashboard."""

import os
from playwright.sync_api import sync_playwright, expect


def click(panel, name):
    panel.get_by_role("button", name=name, exact=True).click()


def state(panel, text):
    expect(panel.locator("strong")).to_have_text(text)


def check_board(page, participants):
    click(participants[0], "Share whiteboard")
    canvases = [p.locator("canvas") for p in participants]
    for p in participants:
        expect(p.locator("small")).to_contain_text("Shared whiteboard", timeout=30000)

    def pixels(y, visible):
        for c in canvases:
            page.wait_for_function(
                "([c,y,on]) => !!c.getContext('2d').getImageData(460,y,1,1).data[3] === on",
                arg=[c.element_handle(), y, visible],
                timeout=6000,
            )

    for i, c in enumerate(canvases):
        c.scroll_into_view_if_needed()
        r = c.bounding_box()
        y = 96 * (i + 1)
        page.mouse.move(r["x"] + 0.2 * r["width"], r["y"] + y * r["height"] / 480)
        page.mouse.down()
        page.wait_for_timeout(80)
        page.mouse.move(r["x"] + 0.8 * r["width"], r["y"] + y * r["height"] / 480)
        pixels(y, True)
        page.mouse.up()
    click(participants[2], "Clear for everyone")
    for y in range(96, 96 * (len(participants) + 1), 96):
        pixels(y, False)


with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_PATH"), headless=True
    )
    page = browser.new_page()
    page.on("pageerror", lambda e: print(e))
    page.set_default_timeout(10000)
    page.goto(os.getenv("LAB_URL", "http://127.0.0.1:8092/"))
    panels = [page.locator("main section").nth(i) for i in range(4)]
    for mode in ("audio", "video"):
        for i, host in enumerate(panels):
            merge = "Merge video calls" if mode == "video" else "Merge calls"
            host.locator(":scope > label select").select_option(mode)
            first, second = panels[(i + 1) % 4], panels[(i + 2) % 4]
            n = str(10001 + (i + 1) % 4)
            m = str(10001 + (i + 2) % 4)
            host.locator(":scope > .dial input").fill(n)
            click(host, "Call " + n)
            click(first, "Answer")
            state(host, "Connected")
            if i % 2:
                second.locator(":scope > label select").select_option(mode)
                second.locator(":scope > .dial input").fill(str(10001 + i))
                click(second, "Call " + str(10001 + i))
                click(host, "Hold & answer")
            else:
                host.get_by_text("Add call", exact=True).click()
                host.locator(".second-line input").fill(m)
                host.locator(".second-line select").select_option(mode)
                click(host, "Start second call")
                click(second, "Answer")
            state(second, "Connected")
            click(host, merge)
            state(host, "Hosting")
            for participant in (host, first, second):
                expect(participant.locator(".conference .member")).to_have_count(3)
                expect(participant.locator(".conference h3")).to_contain_text(
                    mode.title() + " conference"
                )
                if mode == "video":
                    expect(participant.locator("figure img")).to_be_visible()
                    expect(participant.locator("figcaption")).to_contain_text("Right")
            participants = [host, first, second]
            if host.get_by_role("button", name="Invite participant").count():
                fourth = panels[(i + 3) % 4]
                host.get_by_label("Participant number").fill(str(10001 + (i + 3) % 4))
                click(host, "Invite participant")
                click(fourth, "Answer")
                participants.append(fourth)
                for panel in participants:
                    expect(panel.locator(".conference .member")).to_have_count(4)
                expect(host.get_by_role("button", name="Split calls")).to_be_disabled()
            check_board(page, participants)
            click(host, "Mute " + n)
            state(first, "Muted in conference")
            targets = ("video", "audio") if mode == "audio" else ("audio", "video")
            for target in targets:
                click(
                    host,
                    "Upgrade to video" if target == "video" else "Downgrade to audio",
                )
                for participant in participants:
                    expect(participant.locator(".conference h3")).to_contain_text(
                        target.title() + " conference"
                    )
                    picture = expect(participant.locator("figure img"))
                    if target == "video":
                        picture.to_be_visible()
                    else:
                        picture.to_be_hidden()
                state(first, "Muted in conference")
            if len(participants) == 4:
                click(fourth, "Leave conference")
                state(fourth, "Idle")
                expect(host.locator(".conference .member")).to_have_count(3)
                expect(host.locator("canvas")).to_be_visible()
            click(host, "Stop sharing")
            for participant in (host, first, second):
                expect(participant.locator("canvas")).to_be_hidden()
            click(host, "Unmute " + n)
            state(first, "In conference")
            if i == 0:
                click(host, "Split calls")
                state(first, "Held by peer")
                click(host, merge)
                state(host, "Hosting")
            if i == 1:
                click(first, "Leave conference")
                state(first, "Idle")
                state(host, "Connected")
                click(host, "End call")
            elif i == 2:
                click(host, "Remove " + m)
                state(second, "Idle")
                state(first, "Connected")
                click(first, "End call")
            else:
                click(host, "End conference")
            for participant in (host, first, second):
                state(participant, "Idle")
            print("PASS conference host", mode, i + 1, flush=True)
    browser.close()
