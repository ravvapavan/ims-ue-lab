"""Simulated display source. No actual screen capture or device access."""

import os
from playwright.sync_api import sync_playwright, expect


def click(panel, label):
    panel.get_by_role("button", name=label, exact=True).click()


with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("CHROMIUM_PATH"), headless=True
    )
    page = browser.new_page()
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""
        window.testCapture = {cancel:false}
        Object.defineProperty(navigator.mediaDevices,'getDisplayMedia',{value:async opts=>{
            if(opts.audio!==false)throw Error("Unexpected audio capture")
            if(testCapture.cancel)throw new DOMException("Cancelled","NotAllowedError")
            const canvas=document.createElement("canvas")
            canvas.width=320;canvas.height=180
            const ctx=canvas.getContext("2d")
            function paint(){ctx.fillStyle=testCapture.color||'red';ctx.fillRect(0,0,320,180)}
            paint()
            const stream=canvas.captureStream(10)
            testCapture.track=stream.getVideoTracks()[0]
            const track=testCapture.track
            const timer=setInterval(()=>track.readyState==='ended'?clearInterval(timer):paint(),60)
            return stream
        }})
    """)
    url = os.getenv("LAB_URL", "http://127.0.0.1:8092/")
    page.goto(url)
    count = int(os.getenv("TEST_PARTICIPANTS", "4"))
    assert 4 <= count <= 8
    panels = [page.locator("main section").nth(i) for i in range(count)]
    a, b, c, d = panels[:4]
    b.locator(":scope > .dial input").fill("10001")
    click(b, "Call 10001")
    click(a, "Answer")
    b.get_by_text("Add call", exact=True).click()
    b.locator(".second-line input").fill("10003")
    click(b, "Start second call")
    click(c, "Answer")
    click(b, "Merge calls")
    # No camera, whiteboard or DC negotiation required. Keep presenting
    # while new guests join, then verify that they receive the live screen.
    click(b, "Share screen")
    page.wait_for_function("document.querySelectorAll('.screen img[src]').length===3")
    for n in range(4, count + 1):
        b.get_by_label("Participant number").fill(str(10000 + n))
        click(b, "Invite participant")
        click(panels[n - 1], "Answer")
        expect(b.locator(".conference .member")).to_have_count(n)
        expect(panels[n - 1].locator(".screen img")).to_have_js_property(
            "naturalWidth", 320
        )
    click(b, "Stop screen sharing")
    expect(page.locator(".screen img:visible")).to_have_count(0)
    click(b, "Share whiteboard")
    expect(d.locator("small")).to_contain_text("Shared whiteboard", timeout=45000)
    page.evaluate("testCapture.cancel=true")
    click(a, "Share screen")
    expect(a.locator(".screen output")).to_contain_text("cancelled")
    page.evaluate("testCapture.cancel=false")
    # A second dashboard must receive the relay, not a local camera preview.
    remote = browser.new_page()
    remote.goto(url)

    def visible_frames(tab, channel):
        tab.wait_for_function(
            """([channel,count])=>{
            const imgs=[...document.querySelectorAll('.screen img:not([hidden])')]
            const ctx=document.createElement('canvas').getContext('2d')
            return imgs.length===count && imgs.every(img=>{
                if(img.naturalWidth!==320)return false
                ctx.drawImage(img,0,0)
                return ctx.getImageData(10,10,1,1).data[channel]>210
            })
        }""",
            arg=[channel, count],
            timeout=12000,
        )

    for i, panel in enumerate(panels):
        page.evaluate("testCapture.color='red'")
        click(panel, "Share screen")
        visible_frames(page, 0)
        visible_frames(remote, 0)
        expect(
            panels[(i + 1) % count].get_by_role("button", name="Screen in use")
        ).to_be_disabled()
        if i == 1:
            click(b, "Upgrade to video")
            expect(d.locator(".conference h3")).to_contain_text("Video conference")
        if i == count - 1:
            click(b, "Downgrade to audio")
            expect(a.locator(".conference h3")).to_contain_text("Audio conference")
        page.evaluate("testCapture.color='blue'")
        visible_frames(remote, 2)
        expect(c.locator("canvas")).to_be_visible()
        if i == 0:
            page.evaluate(
                "testCapture.track.stop(); testCapture.track.dispatchEvent(new Event('ended'))"
            )
        elif i == 2:
            click(remote.locator("main section").nth(i), "Stop screen sharing")
        elif i == count - 1:
            click(panel, "Leave conference")
        else:
            click(panel, "Stop screen sharing")
        page.wait_for_function("testCapture.track.readyState==='ended'")
        for tab in (page, remote):
            expect(tab.locator(".screen img:visible")).to_have_count(0)
        expect(b.locator("strong")).to_have_text("Hosting")
        print("PASS screen presenter", i + 1, flush=True)
    click(b, "Share screen")
    expect(b.get_by_role("button", name="Stop screen sharing")).to_be_visible()
    remote.wait_for_function("document.querySelectorAll('.screen img[src]').length>0")
    click(b, "End conference")
    page.wait_for_function("testCapture.track.readyState==='ended'")
    for panel in panels:
        expect(panel.locator("strong")).to_have_text("Idle")
    assert not errors, errors
    browser.close()
