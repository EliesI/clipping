"""Fichiers servis par liens signés du stockage objet : lecture et téléchargement d'un clip depuis le navigateur."""
from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, account_owning_clip, log_in


def test_clip_plays_and_downloads_from_storage():
    with account_owning_clip() as email, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        # le Chromium de Playwright ne décode pas le H.264 : on vérifie la redirection et la lecture par le stockage
        with page.expect_response(lambda r: r.url.startswith("http://localhost:9000/")) as resp:
            log_in(page, email, f"/fr/app/clips/{CLIP}")
        assert resp.value.status in (200, 206)
        video = page.locator("main video")
        expect(video).to_be_visible()
        assert video.evaluate("v => v.currentSrc").startswith(f"{BASE}/backend/clips/{CLIP}/render")
        link = page.get_by_role("link", name="Télécharger le MP4")
        assert link.get_attribute("href").endswith("&download=1")
        with page.expect_download() as dl:
            link.click()
        assert dl.value.suggested_filename == f"clipy-clip-{CLIP}.mp4"
        browser.close()
