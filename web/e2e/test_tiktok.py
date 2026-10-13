"""Publication sur TikTok (spec 2026-10-13), dans un vrai navigateur, sans appel à TikTok : onglet « Comptes connectés »
visible seulement pour un compte autorisé, départ vers TikTok (adresse d'autorisation), bouton de la fiche du clip et de
l'éditeur, fenêtre de publication sans compte relié. L'accès d'avant est remis à la fin.
Lancement : E2E_CLIP_ID=13 E2E_PYTEST_ARGS='test_tiktok.py' docker compose --profile tools run --rm e2e"""
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, account_owning_clip, api, log_in


def test_tiktok_hidden_then_connect_and_publish_entry_points():
    previous = api("GET", "/admin/tiktok/access")["value"]
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            api("PUT", "/admin/tiktok/access", {"value": ""})
            log_in(page, email, "/fr/app/settings")
            expect(page.get_by_role("tab", name="Profil")).to_be_visible()
            expect(page.get_by_role("tab", name="Comptes connectés")).to_have_count(0)

            api("PUT", "/admin/tiktok/access", {"value": "all"})
            page.goto(f"{BASE}/fr/app/settings?onglet=accounts")
            expect(page.get_by_role("tab", name="Comptes connectés")).to_have_attribute("aria-selected", "true")
            connect = page.get_by_role("link", name="Connecter TikTok")
            expect(connect).to_have_attribute("href", "/backend/tiktok/start")
            r = page.request.get(f"{BASE}/backend/tiktok/start", max_redirects=0)
            assert r.status == 302, r.status
            target = r.headers["location"]
            q = parse_qs(urlsplit(target).query)
            assert target.startswith("https://www.tiktok.com/v2/auth/authorize/")
            assert q["scope"] == ["user.info.basic,video.upload,video.publish"] and q["redirect_uri"][0].endswith(
                "/backend/tiktok/callback")
            # retour de TikTok avec un state inconnu : renvoi aux paramètres avec l'erreur (site_url du serveur), puis
            # message affiché et adresse nettoyée
            r = page.request.get(f"{BASE}/backend/tiktok/callback?code=x&state=y", max_redirects=0)
            assert r.headers["location"].endswith("/fr/app/settings?onglet=accounts&tiktok=erreur"), r.headers
            page.goto(f"{BASE}/fr/app/settings?onglet=accounts&tiktok=erreur")
            expect(page.get_by_text("La connexion à TikTok a échoué, réessaie")).to_be_visible()
            page.wait_for_url("**/app/settings?onglet=accounts")

            page.goto(f"{BASE}/fr/app/clips?clip={CLIP}")
            button = page.get_by_role("button", name="Publier sur TikTok")
            expect(button).to_be_visible(timeout=15000)
            button.click()
            dialog = page.get_by_role("dialog", name="Publier sur TikTok")
            expect(dialog.get_by_text("Connecte d'abord ton compte TikTok dans les paramètres.")).to_be_visible()
            expect(dialog.get_by_role("link", name="Connecter TikTok")).to_be_visible()
            page.screenshot(path="artifacts/tiktok-sans-compte.png")

            page.goto(f"{BASE}/fr/app/clips/{CLIP}/edit")
            link = page.get_by_role("link", name="Publier sur TikTok")
            expect(link).to_have_attribute("href", f"/fr/app/clips?clip={CLIP}&publier=tiktok", timeout=20000)
            page.goto(f"{BASE}/fr/app/clips?clip={CLIP}&publier=tiktok")
            expect(page.get_by_role("dialog", name="Publier sur TikTok")).to_be_visible(timeout=15000)
            assert not errors, errors
            browser.close()
    finally:
        api("PUT", "/admin/tiktok/access", {"value": previous})


CREATOR = {"nickname": "Sly", "username": "sly", "display_name": "Sly", "avatar": None,
           "privacy_options": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"], "comment_disabled": False,
           "duet_disabled": True, "stitch_disabled": False, "max_duration_s": 600}


def test_tiktok_publish_dialog_with_a_linked_account():
    """Compte relié simulé (réponses de l'API interceptées) : fenêtre complète, accessible, sans débordement ; la
    requête de publication part avec les choix faits."""
    import json

    from checks import assert_axe_clean, assert_no_overflow, settle
    previous = api("GET", "/admin/tiktok/access")["value"]
    sent = []
    try:
        api("PUT", "/admin/tiktok/access", {"value": "all"})
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            for width, height in ((1280, 900), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.route("**/backend/tiktok/account", lambda r: r.fulfill(json={"enabled": True, "account": {
                    "platform": "tiktok", "display_name": "Sly", "avatar": None, "status": "ok"}}))
                page.route("**/backend/tiktok/creator", lambda r: r.fulfill(json=CREATOR))

                def post(route):
                    if route.request.method == "POST":
                        sent.append(json.loads(route.request.post_data))
                        return route.fulfill(json={"id": 1, "state": "scheduled"})
                    return route.fulfill(json={"posts": []})
                page.route(f"**/backend/clips/{CLIP}/tiktok", post)
                log_in(page, email, f"/fr/app/clips?clip={CLIP}&publier=tiktok")
                dialog = page.get_by_role("dialog", name="Publier sur TikTok")
                expect(dialog.get_by_text("@sly")).to_be_visible(timeout=15000)
                publish = dialog.get_by_role("button", name="Publier", exact=True)
                expect(publish).to_be_disabled()
                dialog.get_by_label("Amis").click()
                dialog.get_by_label("Contenu commercial").click()
                dialog.get_by_label("Ta marque").click()
                expect(dialog.get_by_text("Ta vidéo sera étiquetée « Contenu promotionnel ».")).to_be_visible()
                settle(page)
                page.screenshot(path=f"artifacts/tiktok-fenetre-{width}.png", full_page=True)
                assert_no_overflow(page)
                assert_axe_clean(page)
                expect(publish).to_be_enabled()
                publish.click()
                expect(dialog).to_be_hidden()
                page.close()
            browser.close()
        assert sent[0]["mode"] == "direct" and sent[0]["privacy"] == "MUTUAL_FOLLOW_FRIENDS" and sent[0]["brand_organic"]
    finally:
        api("PUT", "/admin/tiktok/access", {"value": previous})
