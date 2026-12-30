"""Offline browser checks. Run with python3 tests/dashboard_browser.py after installing Playwright and Chromium."""

import csv
import time
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

from support import load_script_module


dashboard = load_script_module("Scripts/dashboard.py", "browser_dashboard")


def channel(index):
    service = {"name": f"vox@freq{index}.service", "active": "active", "enabled": "enabled", "ok": True}
    return {
        "name": f"freq{index}",
        "display_name": ["Road", "Dispatcher", "Yard", ""][index],
        "frequency_mhz": str(160.5 + index / 10),
        "pulse_source_exists": True,
        "service": service,
        "last_save": {"age_seconds": 12},
        "recent_recordings": {"hourly_end_epoch": int(time.time()), "hourly_saves": [None] * 4 + [index + 1] * 20},
    }


def run():
    stamp = datetime.now(timezone.utc)
    status = {
        "host": "example",
        "identity": {"location": "North", "description": "<img src=x>"},
        "site": "RailWave demo",
        "generated_at": stamp.isoformat(),
        "overall": "ok",
        "runtime": {"uptime_seconds": 610},
        "timers": [],
        "services": [],
        "channels": [channel(0)],
        "checks": [],
        "events": {},
        "rclone": {"configured": False},
        "pulse": {"sources": []},
        "storage": {"filesystems": [], "pending_recordings": {"count": 0, "total_bytes": 0}},
        "network": {"ip_addresses": [], "latest_check": {"available": False}},
    }
    trends = [{"epoch": int(time.time()) // 3600 * 3600, "samples": 1, "metrics": {"temperature_c": [42, 1]}, "saves": {"freq0": 3}}]
    client = dashboard.app.test_client()
    errors = []
    probes = []

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/trends":
            return route.fulfill(json=trends)
        if path == "/api/overview":
            probes.append(path)
        response = client.get(path)
        route.fulfill(body=response.data, status=response.status_code, content_type=response.content_type)

    with patch.object(dashboard, "dashboard_status", return_value=status), sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(color_scheme="light")
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", serve)
        page.goto("http://recorder.test/")
        expect(page.locator(".channel .pill")).to_have_text("Just saved")
        expect(page.locator("#identity")).to_contain_text("<img src=x>")
        expect(page.locator("#identity img")).to_have_count(0)
        assert page.locator(".brand img").evaluate("img=>img.naturalWidth>0")
        for width in [1366, 1024, 901, 768, 701, 390, 320]:
            page.set_viewport_size({"width": width, "height": 920})
            for n in range(1, 5):
                status["channels"] = [channel(i) for i in range(n)]
                page.click("#refresh")
                expect(page.locator(".channel")).to_have_count(n)
                expect(page.locator("#activity .group i")).to_have_count(24 * n)
                tops = page.locator(".channel").evaluate_all("items=>items.map(i=>i.offsetTop)")
                assert len(set(tops)) == (n if width <= 700 else (2 if n == 4 else 1)), (width, n)
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (width, n)
        page.emulate_media(color_scheme="dark")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.click("#preferences summary")
        for seconds in ("15", "60", "300", "30", "0"):
            page.select_option("#interval", seconds)
        page.select_option("#theme", "light")
        page.clock.install()
        page.reload()
        expect(page.locator("#interval")).to_have_value("0")
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        expect(page.locator(".channel")).to_have_count(4)
        before = len(probes)
        page.clock.fast_forward(901000)
        expect(page.locator("#freshness")).to_be_visible()
        assert len(probes) == before
        status["generated_at"] = page.evaluate("new Date().toISOString()")
        page.click("#refresh")
        expect(page.locator("#freshness")).to_be_hidden()
        page.click('nav [href="#trends"]')
        expect(page.locator("#charts .plot")).to_have_count(2)
        for period in ("168", "720", "24"):
            page.select_option("#range", period)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.click('nav [href="#diagnostics"]')
        expect(page.locator("#details")).to_contain_text("Software")
        page.route("**/api/overview", lambda route: route.abort())
        page.click("#refresh")
        expect(page.locator("#error")).to_contain_text("Refresh failed")
        assert not errors, errors
        page.close()
        simulator = load_script_module("Scripts/dashboard_simulator.py", "simulator")
        client = simulator.create_app(4).test_client()

        def demo(route):
            req = route.request
            response = client.open(urlsplit(req.url).path, method=req.method, data=req.post_data, content_type=req.headers.get("content-type"))
            if response.status_code == 303:
                response = client.get("/")
            route.fulfill(body=response.data, status=response.status_code, content_type=response.content_type)

        page = browser.new_page(timezone_id="America/Toronto")
        page.route("**/*", demo)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto("http://recorder.test/")
        expect(page.locator(".channel")).to_have_count(4)
        page.select_option("[name=fault]", "vox")
        page.click(".demo button")
        expect(page.locator(".channel .pill").first).to_have_text("Offline")
        page.select_option("#filter", "Recording")
        expect(page.locator(".event")).to_have_count(1)

        def export(selector):
            with page.expect_download() as capture:
                page.click(selector)
            with capture.value.path().open(newline="") as f:
                return list(csv.reader(f))

        assert export("#export-events")[1][1:] == ["Recording", "Recorder failed"]
        page.click("#preferences summary")
        page.click("#monitor")
        expect(page.locator("header")).to_be_hidden()
        page.click("#exit-monitor")
        expect(page.locator("header")).to_be_visible()
        page.goto("http://recorder.test/#trends")
        page.select_option("#range", "720")
        expect(page.locator("#heat td")).to_have_count(168)
        expect(page.locator("#comparison")).to_contain_text("Yesterday")
        data = export("#export-stats")
        assert len(data) == 721 and int(data[1][2]) == sum(map(int, data[1][3:7]))
        for width in (1280, 390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        # Local calendar totals must include both 1am hours during fall-back.
        page.evaluate("""() => {
          hours=Array.from({length:25},(_,i)=>({epoch:Date.parse('2026-11-01T04:00:00Z')/1000+i*3600,saves:{a:1},metrics:{}}));
          patterns(hours, hours.at(-1).epoch/3600+2);
        }""")
        expect(page.locator("#comparison")).to_contain_text("25 saves · 25h observed")
        assert not errors, errors
        browser.close()
    print("Dashboard browser checks passed")


if __name__ == "__main__":
    run()
