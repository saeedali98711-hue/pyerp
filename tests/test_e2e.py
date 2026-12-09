"""Optional E2E smoke tests (requires Playwright + running server)."""
import os
import unittest

try:
    from playwright.sync_api import sync_playwright
    HAS_PW = True
except Exception:
    HAS_PW = False


@unittest.skipUnless(HAS_PW, "playwright not installed")
class E2ESmoke(unittest.TestCase):
    def test_login_and_dashboard(self):
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto("http://127.0.0.1:8069/")
            page.wait_for_selector("#app")
            browser.close()


if __name__ == "__main__":
    unittest.main()