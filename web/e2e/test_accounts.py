"""Parcours des comptes : inscription (pseudo compris) → tableau de bord vide ; pseudo déjà pris ; lien profond →
connexion → éditeur → tableau de bord → fiche clip → éditeur (en-têtes COEP) ; déconnexion ; formulaire de connexion
réellement envoyé avant hydratation (POST, aucun identifiant dans les URL), idem Paramètres > Sécurité ; session
expirée puis navigation client → connexion ; page concernée d'un retour d'aide ; barre latérale (repli Ctrl+B /
Cmd+B gardé, tiroir mobile)."""
import re

from playwright.sync_api import expect, sync_playwright

from helpers import (BASE, CLIP, PASSWORD, SESSION_COOKIE, account_owning_clip, api, delete_account,
                     disposable_account, end_session, fill_login, new_identity, session_cookie, session_token,
                     wait_hydrated)


def _fill_signup(page, email: str, username: str) -> None:
    expect(page.get_by_role("button", name="Créer mon compte")).to_be_enabled()    # page hydratée
    page.get_by_label("E-mail").fill(email)
    page.get_by_label("Pseudo").fill(username)
    page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
    page.get_by_label("Confirmer le mot de passe", exact=True).fill(PASSWORD)
    page.get_by_role("checkbox").check()


def test_signup_gives_empty_dashboard_then_username_taken():
    email, username = new_identity()
    other, _ = new_identity()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{BASE}/fr", wait_until="load")
            page.get_by_role("link", name="Créer un compte").first.click()
            page.wait_for_url(re.compile(r"/fr/inscription"))
            _fill_signup(page, email, username)
            expect(page.get_by_text(f"@{username} est disponible")).to_be_visible(timeout=10000)
            page.get_by_role("button", name="Créer mon compte").click()
            page.wait_for_url(f"{BASE}/fr/app", timeout=20000)    # cookie posé à travers le relais /backend
            expect(page.get_by_text("Confirme ton adresse e-mail pour payer")).to_be_visible()
            expect(page.get_by_text("Aucun clip pour l'instant").first).to_be_visible()
            expect(page.get_by_role("heading", name=f"Bonjour @{username}")).to_be_visible()

            # même pseudo depuis un autre navigateur : annoncé pendant la saisie, puis refusé à l'envoi
            page2 = browser.new_context().new_page()
            page2.goto(f"{BASE}/fr/inscription", wait_until="load")
            _fill_signup(page2, other, username)
            expect(page2.get_by_text("Ce pseudo est déjà pris").first).to_be_visible(timeout=10000)
            page2.get_by_role("button", name="Créer mon compte").click()
            expect(page2.get_by_role("main").get_by_role("alert")).to_have_text("Ce pseudo est déjà pris")
            expect(page2).to_have_url(re.compile(r"/fr/inscription"))
            browser.close()
    finally:
        delete_account(email)
        delete_account(other)     # ne doit pas exister ; supprimé par sécurité


def test_owner_flow_and_logout():
    with account_owning_clip() as email, sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        edit = f"/fr/app/clips/{CLIP}/edit"
        page.goto(f"{BASE}{edit}", wait_until="load")
        page.wait_for_url(f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F{CLIP}%2Fedit")
        fill_login(page, email)                                  # formulaire de la page : retour à l'éditeur
        page.wait_for_url(f"{BASE}{edit}", timeout=20000)
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)

        page.goto(f"{BASE}/fr/app", wait_until="load")
        page.locator(f"a[href='/fr/app/clips/{CLIP}']").first.click()
        page.wait_for_url(f"{BASE}/fr/app/clips/{CLIP}")
        link = page.get_by_role("link", name="Modifier dans l'éditeur")
        expect(link).to_be_visible(timeout=20000)
        with page.expect_navigation() as nav:                    # EditorLink : chargement complet
            link.click()
        assert nav.value.url == f"{BASE}{edit}"
        assert nav.value.headers.get("cross-origin-embedder-policy") == "require-corp"
        assert nav.value.headers.get("cross-origin-opener-policy") == "same-origin"
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)

        page.goto(f"{BASE}/fr/app", wait_until="load")
        page.locator("[data-sidebar=footer] button[data-sidebar=menu-button]").click()
        page.get_by_role("menuitem", name="Se déconnecter").click()
        page.wait_for_url(f"{BASE}/fr", timeout=20000)
        page.goto(f"{BASE}{edit}", wait_until="load")
        expect(page).to_have_url(f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F{CLIP}%2Fedit")
        page.goto(f"{BASE}/fr/app/clips/{CLIP}", wait_until="load")   # lien profond du backoffice conservé
        expect(page).to_have_url(f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F{CLIP}")


def test_login_before_hydration_keeps_credentials_out_of_url():
    """Formulaire de connexion réellement envoyé avant hydratation (scripts de la page bloqués, bouton réactivé de
    force pour simuler un envoi natif) : la requête part en POST vers la page elle-même et ni l'e-mail ni le mot de
    passe n'apparaissent dans l'adresse finale ni dans l'URL d'aucune requête émise."""
    email = "e2e-fuite@exemple.test"
    with sync_playwright() as p:
        page = p.chromium.launch().new_page()
        page.route("**/_next/static/**/*.js", lambda route: route.abort())     # React ne s'hydrate jamais
        requests = []
        page.on("request", lambda r: requests.append((r.method, r.url, r.is_navigation_request())))
        page.goto(f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp", wait_until="load")
        form = page.locator("form")
        assert form.get_attribute("method") == "post" and form.get_attribute("action") is None
        button = page.get_by_role("button", name="Se connecter")
        expect(button).to_be_disabled()                                        # garde normale avant hydratation
        assert not form.evaluate("f => Object.keys(f).some(k => k.startsWith('__react'))")
        page.get_by_label("E-mail").fill(email)
        page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
        button.evaluate("b => b.removeAttribute('disabled')")                  # envoi natif forcé
        requests.clear()
        with page.expect_navigation(wait_until="load"):
            button.click()
        posts = [(m, u) for m, u, nav in requests if nav]
        assert posts and posts[0][0] == "POST", f"envoi attendu en POST : {posts}"
        assert posts[0][1] == f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp"
        for url in [page.url] + [u for _, u, _ in requests]:
            assert "fuite" not in url and "motdepasse" not in url and "password=" not in url and "email=" not in url, url


def test_password_change_before_hydration_keeps_passwords_out_of_url():
    """Paramètres > Sécurité envoyé avant hydratation (scripts bloqués, bouton réactivé de force) : POST vers la page
    elle-même, aucun mot de passe dans l'adresse finale ni dans l'URL d'une requête."""
    with disposable_account() as (email, _), sync_playwright() as p:
        ctx = p.chromium.launch().new_context()
        ctx.add_cookies([session_cookie(email)])
        page = ctx.new_page()
        page.route("**/_next/static/**/*.js", lambda route: route.abort())     # React ne s'hydrate jamais
        requests = []
        page.on("request", lambda r: requests.append((r.method, r.url, r.is_navigation_request())))
        page.goto(f"{BASE}/fr/app/settings?onglet=security", wait_until="load")
        form = page.locator("form", has=page.get_by_label("Mot de passe actuel"))
        assert form.get_attribute("method") == "post" and form.get_attribute("action") is None
        button = page.get_by_role("button", name="Changer le mot de passe")
        expect(button).to_be_disabled()
        page.get_by_label("Mot de passe actuel").fill("ancienfuite123")
        page.get_by_label("Nouveau mot de passe", exact=True).fill("nouveaufuite456")
        page.get_by_label("Confirmer le nouveau mot de passe").fill("nouveaufuite456")
        button.evaluate("b => b.removeAttribute('disabled')")                  # envoi natif forcé
        requests.clear()
        with page.expect_navigation(wait_until="load"):
            button.click()
        posts = [(m, u) for m, u, nav in requests if nav]
        assert posts and posts[0][0] == "POST", f"envoi attendu en POST : {posts}"
        for url in [page.url] + [u for _, u, _ in requests]:
            assert "fuite" not in url and "current=" not in url and "next=" not in url, url


def test_expired_session_then_client_navigation_goes_to_login():
    """Session fermée côté API pendant que la page est ouverte : un lien du backoffice (navigation client, la mise en
    page commune n'est pas réexécutée) mène à la connexion, avec retour à la page visée."""
    with disposable_account() as (email, _), sync_playwright() as p:
        ctx = p.chromium.launch().new_context(viewport={"width": 1440, "height": 900})
        token = session_token(email)
        ctx.add_cookies([{"name": SESSION_COOKIE, "value": token, "url": BASE, "httpOnly": True, "sameSite": "Lax"}])
        page = ctx.new_page()
        page.goto(f"{BASE}/fr/app", wait_until="load")
        wait_hydrated(page)
        end_session(token)
        page.get_by_role("link", name="Mes clips", exact=True).click()
        page.wait_for_url(f"{BASE}/fr/connexion?suite=%2Ffr%2Fapp%2Fclips", timeout=20000)
        expect(page.get_by_role("button", name="Se connecter")).to_be_visible()


def test_feedback_records_previous_page_after_client_navigation():
    """Retour envoyé depuis l'aide atteinte par la barre latérale : la page concernée est la page quittée (et non
    `document.referrer`, resté sur la page de connexion)."""
    with disposable_account() as (email, _), sync_playwright() as p:
        ctx = p.chromium.launch().new_context(viewport={"width": 1440, "height": 900})
        ctx.add_cookies([session_cookie(email)])
        page = ctx.new_page()
        page.goto(f"{BASE}/fr/app/clips", wait_until="load")
        wait_hydrated(page)
        page.get_by_role("link", name="Aide", exact=True).click()
        page.wait_for_url(f"{BASE}/fr/app/help")
        send = page.get_by_role("button", name="Envoyer")
        expect(send).to_be_enabled()
        page.get_by_label("Ton message").fill("Retour e2e : page concernée")
        send.click()
        expect(page.get_by_text("Merci, ton retour a bien été envoyé.")).to_be_visible(timeout=10000)
        mine = [f for f in api("GET", "/admin/feedback?limit=500") if f["email"] == email]
        assert [f["page"] for f in mine] == ["/fr/app/clips"], mine


def test_sidebar_collapse_shortcut_and_mobile_drawer():
    with disposable_account() as (email, username), sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_cookies([session_cookie(email)])
        page = ctx.new_page()
        page.goto(f"{BASE}/fr/app", wait_until="load")
        sidebar = page.locator("[data-slot=sidebar][data-state]")
        expect(sidebar).to_have_attribute("data-state", "expanded")
        page.locator("body").press("Control+b")
        expect(sidebar).to_have_attribute("data-state", "collapsed")
        page.reload(wait_until="load")                            # état gardé (cookie lu côté serveur)
        expect(sidebar).to_have_attribute("data-state", "collapsed")
        page.locator("body").press("Control+b")
        expect(sidebar).to_have_attribute("data-state", "expanded")
        page.locator("body").press("Meta+b")                                  # Cmd+B (macOS)
        expect(sidebar).to_have_attribute("data-state", "collapsed")
        page.locator("body").press("Meta+b")
        expect(sidebar).to_have_attribute("data-state", "expanded")

        mobile = browser.new_context(viewport={"width": 390, "height": 844})
        mobile.add_cookies([session_cookie(email)])
        page = mobile.new_page()
        page.goto(f"{BASE}/fr/app", wait_until="load")
        nav = page.get_by_role("link", name="Mes clips", exact=True)
        expect(nav).to_have_count(0)                              # barre latérale fermée sous 768 px
        page.get_by_role("button", name="Afficher ou masquer la barre latérale").click()
        drawer = page.get_by_role("dialog")
        expect(drawer).to_be_visible()
        expect(drawer.get_by_text(f"@{username}")).to_be_visible()
        drawer.get_by_role("link", name="Mes clips", exact=True).click()
        page.wait_for_url(f"{BASE}/fr/app/clips")
        expect(page.get_by_role("dialog")).to_have_count(0)       # le tiroir se ferme après la navigation
        browser.close()
