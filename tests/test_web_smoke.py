"""Browser smoke test for the mobile web / PWA client (uses installed Chrome or Edge)."""

import os
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

WEB_URL = (Path(__file__).resolve().parent.parent / "web" / "index.html").as_uri()
BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


@unittest.skipUnless(any(os.path.exists(p) for p in BROWSER_CANDIDATES), "No local Chrome/Edge browser")
class WebSmokeTest(unittest.TestCase):
    def test_demo_chat_and_dispatch(self):
        exe = next(p for p in BROWSER_CANDIDATES if os.path.exists(p))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=exe, headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(WEB_URL)
            page.evaluate("localStorage.clear()")
            page.reload()

            page.wait_for_selector("#appShell:not(.hidden)")
            self.assertTrue(page.locator("#profileScreen").is_hidden())
            self.assertLess(page.locator(".header").bounding_box()["y"], 100)
            self.assertGreater(page.locator("#channelList .side-item").count(), 5)
            self.assertGreater(page.locator("#chatContainer .bubble").count(), 0)

            # Send a chat message
            page.fill("#messageInput", "Hello from web smoke test")
            page.click("#composer button[type=submit]")
            page.wait_for_selector("text=Hello from web smoke test")

            # Dispatch view (mobile: open drawer, tap Dispatch Board)
            page.click("#openDrawer")
            page.click("#sideTasks")
            page.wait_for_selector("#tasksView:not(.hidden)")
            self.assertEqual(page.locator("#taskStats .stat").count(), 6)
            self.assertGreaterEqual(page.locator("#taskList .task-card").count(), 3)
            page.click("#btnNewTask")
            page.fill("form input[name=title]", "Web test delivery task")
            page.select_option("form select[name=assignee]", "usr_peon1")
            page.click("#modalRoot form button[type=submit]")
            page.wait_for_selector("text=Web test delivery task")

            # Admin can accept a task
            card = page.locator("#taskList .task-card", has_text="Web test delivery task")
            card.get_by_role("button", name="Accept").click()
            page.wait_for_selector("text=Accepted")

            # Switch to peon identity via options menu
            page.click("#openDrawer")
            page.click("#btnMenu")
            page.get_by_role("button", name="Act as: Ravi (Peon)").click()
            page.wait_for_selector("text=Ravi (Peon)")
            self.assertGreater(page.locator("#taskList .task-card").count(), 0)
            self.assertEqual(errors, [], f"Browser JS errors: {errors}")
            browser.close()

    def test_timetable_tab_for_admin_and_teachers_only(self):
        exe = next(p for p in BROWSER_CANDIDATES if os.path.exists(p))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=exe, headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(WEB_URL)
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector("#appShell:not(.hidden)")

            # Admin sees the Timetable tab on a phone and sample periods
            self.assertTrue(page.locator("#viewTimetable").is_visible())
            page.click("#viewTimetable")
            page.wait_for_selector("#timetableView:not(.hidden)")
            self.assertGreaterEqual(page.locator("#timetableList .tt-card").count(), 5)

            # Admin assigns a period to a specific staff member and edits its time
            page.click("#btnAddPeriod")
            page.fill("#modalRoot form input[name=subject]", "History")
            page.fill("#modalRoot form input[name=class]", "Grade 6 A")
            page.select_option("#modalRoot form select[name=teacherId]", "usr_math")
            page.click("#modalRoot form button[type=submit]")
            page.wait_for_selector("#timetableList .tt-card:has-text('History')")
            self.assertIn("Ms. Rivera", page.locator("#timetableList .tt-card:has-text('History')").inner_text())
            page.locator("#timetableList .tt-card:has-text('History') button", has_text="Edit time").click()
            page.fill("#modalRoot form input[name=start]", "13:30")
            page.fill("#modalRoot form input[name=end]", "14:15")
            page.click("#modalRoot form button[type=submit]")
            page.wait_for_selector("#timetableList .tt-card:has-text('13:30 – 14:15')")
            page.select_option("#ttStaffFilter", "usr_math")
            self.assertGreater(page.locator("#timetableList .tt-card").count(), 0)
            page.select_option("#ttStaffFilter", "all")

            # Teacher sees only their own periods by default, read-only
            page.click("#openDrawer")
            page.click("#btnMenu")
            page.get_by_role("button", name="Act as: Ms. Rivera").click()
            page.wait_for_selector("label.tt-check:not(.hidden)")
            page.click("#closeDrawer")
            page.click("#viewTimetable")
            self.assertGreater(page.locator("#timetableList .tt-card").count(), 0)
            self.assertEqual(page.locator("#btnAddPeriod").is_visible(), False)
            self.assertEqual(page.locator("#timetableList .tt-actions").count(), 0)

            # Security can view the timetable read-only, with no add button
            page.click("#openDrawer")
            page.click("#btnMenu")
            page.get_by_role("button", name="Act as: Gate Officer").click()
            page.wait_for_selector("#btnAddPeriod", state="hidden")
            self.assertTrue(page.locator("#viewTimetable").is_visible())
            self.assertFalse(page.locator("#viewStaff").is_visible())
            self.assertEqual(errors, [], f"Browser JS errors: {errors}")
            browser.close()

    def test_admin_staff_management_tab(self):
        exe = next(p for p in BROWSER_CANDIDATES if os.path.exists(p))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=exe, headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(WEB_URL)
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector("#appShell:not(.hidden)")

            self.assertTrue(page.locator("#viewStaff").is_visible())
            page.click("#viewStaff")
            page.wait_for_selector("#staffView:not(.hidden)")
            self.assertGreaterEqual(page.locator("#staffList .staff-card").count(), 10)

            # Add a staff member from the tab.
            page.click("#btnAddStaff")
            page.fill("#modalRoot form input[name=fullName]", "Anita Sharma")
            page.select_option("#modalRoot form select[name=role]", "non_teaching")
            page.click("#modalRoot form button[type=submit]")
            card = page.locator("#staffList .staff-card", has_text="Anita Sharma")
            card.wait_for()
            self.assertIn("Non-Teaching Staff", card.inner_text())

            # Search filter and edit.
            page.fill("#staffSearch", "Anita")
            self.assertEqual(page.locator("#staffList .staff-card").count(), 1)
            card.get_by_role("button", name="Edit").click()
            page.fill("#modalRoot form input[name=fullName]", "Anita Verma")
            page.click("#modalRoot form button[type=submit]")
            page.wait_for_selector("#staffList .staff-card:has-text('Anita Verma')")

            # Non-admin staff cannot see the tab.
            page.fill("#staffSearch", "")
            page.click("#openDrawer")
            page.click("#btnMenu")
            page.get_by_role("button", name="Act as: Ravi (Peon)").click()
            page.wait_for_selector("#viewStaff", state="hidden")
            page.click("#closeDrawer")
            self.assertFalse(page.locator("#viewStaff").is_visible())
            self.assertEqual(errors, [], f"Browser JS errors: {errors}")
            browser.close()


if __name__ == "__main__":
    unittest.main()
