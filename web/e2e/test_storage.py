"""Fichiers servis par liens signés du stockage objet : lecture et téléchargement d'un clip depuis le navigateur."""
from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, account_owning_clip, log_in


def test_clip_plays_and_downloads_from_storage():
    with account_owning_clip() as email, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        log_in(page, email, f"/fr/app/clips/{CLIP}")
        video = page.locator("main video")
        expect(video).to_be_visible()
        page.wait_for_function("v => v.readyState >= 1", arg=video.element_handle(), timeout=20000)
        assert video.evaluate("v => v.currentSrc").startswith(f"{BASE}/backend/clips/{CLIP}/render")
        # la ressource réellement lue vient du stockage (redirection suivie)
        with page.expect_response(lambda r: r.url.startswith("http://localhost:9000/")) as resp:
            video.evaluate("v => { v.currentTime = 1; }")
        assert resp.value.status in (200, 206)
        link = page.get_by_role("link", name="Télécharger le MP4")
        assert link.get_attribute("href").endswith("&download=1")
        with page.expect_download() as dl:
            link.click()
        assert dl.value.suggested_filename == f"clipy-clip-{CLIP}.mp4"
        browser.close()
