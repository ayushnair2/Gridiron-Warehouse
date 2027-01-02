"""Every page in a real browser at phone width: nothing may be wider than the screen.

AppTest has no layout, so this starts the app on the fake release and measures it in Chromium.
"""

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from fake_extras import SNAPPER
from test_app import ALLEN, APP, published  # noqa: F401

# read from the menu, so a new page is measured without being listed here
PATHS = re.findall(r'_page\("\w+", "[^"]+", "([\w-]+)"', Path(APP).read_text())
DETAILS = [f"player?player={ALLEN}&season=2026", "teams?team=BUF", "matchups?game=2026_15_KC_BUF",
           f"roster?player={SNAPPER}", "roster?team=BUF&season=2026", "roster?name=zzz"]


@pytest.fixture(scope="module")
def site(published, tmp_path_factory):  # noqa: F811
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    folder = tmp_path_factory.mktemp("site")
    env = {**os.environ, "GRIDIRON_DATA_SOURCE": "snapshot", "GRIDIRON_SNAPSHOT_URL": published.as_uri(), "GRIDIRON_SNAPSHOT_DIR": str(folder / "cache")}
    with open(folder / "log", "w") as log:
        server = subprocess.Popen([sys.executable, "-m", "streamlit", "run", APP, "--server.headless", "true", "--server.address", "127.0.0.1",
                                   "--server.port", str(port), "--browser.gatherUsageStats", "false"], env=env, stdout=log, stderr=log)
    url = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(url + "_stcore/health", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail((folder / "log").read_text())
        yield url
    finally:
        server.kill()  # Streamlit waits for open pages when asked politely
        server.wait(10)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _open(browser, url, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(url)
    page.wait_for_selector(".gw-foot", timeout=60_000)
    page.wait_for_function("document.querySelector('[data-testid=stApp]').dataset.testScriptState === 'notRunning'", timeout=60_000)
    page.wait_for_timeout(500)  # charts are drawn after the script ends
    return page


def test_the_menu_was_read():
    assert len(PATHS) >= 22 and {"home", "explorer", "studio", "roster"} <= set(PATHS)


@pytest.mark.parametrize("width", [360, 390])
@pytest.mark.parametrize("path", PATHS + DETAILS)
def test_no_page_is_wider_than_a_phone(site, browser, path, width):
    page = _open(browser, site + ("" if path == "home" else path), width)
    assert page.locator("[data-testid=stException]").count() == 0
    over = page.evaluate("""() => { const m = document.querySelector('[data-testid=stMain]');
        return Math.max(m.scrollWidth - m.clientWidth, document.documentElement.scrollWidth - innerWidth) }""")
    page.close()
    assert over <= 0, f"{path} is {over}px wider than a {width}px screen"


def test_explorers_heading_and_button_share_a_line_on_a_desktop(site, browser):
    page = _open(browser, site + "explorer", 1440)
    heading = page.locator(".gw-section .t").first
    assert heading.locator(".gw-make").count() == 1
    assert heading.bounding_box()["height"] < 30
    page.close()
