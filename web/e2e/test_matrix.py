"""Matrice responsive et accessibilité : chaque page × fr/en × clair/sombre × 360/390/768/1024/1440 px.
Pour chacune : aucun débordement horizontal (hors conteneurs `data-scroll-x`), aucune violation axe WCAG 2.1 AA,
capture dans artifacts/. Données longues : le clip testé porte un titre TikTok de 120 caractères sans espace
(enregistré par l'API admin ; lignes `clip` et `clip_metadata` du clip remises à l'identique en base à la fin).

Optimisation : un seul navigateur, deux pages réutilisées (sans session / avec la session d'un compte jetable
propriétaire du clip testé) ; largeur, thème et langue changent par cookies et émulation, sans nouveau contexte."""
import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
import pytest
from playwright.sync_api import sync_playwright

from checks import settle, assert_axe_clean, assert_no_overflow
from helpers import BASE, CLIP, account_owning_clip, api, session_cookie
from pages import PAGES

pytestmark = pytest.mark.matrix

LOCALES = ("fr", "en")
THEMES = ("light", "dark")
WIDTHS = (360, 390, 768, 1024, 1440)
ARTIFACTS = Path(__file__).parent / "artifacts"
DB = os.environ.get("E2E_DATABASE_URL", "postgresql://clip:clip@db:5432/clip")
LONG_TITLE = ("Antidisestablishmentarianism" * 5)[:120]

# largeur à l'extérieur, page à l'intérieur : les tests voisins partagent largeur, langue et thème
CASES = [pytest.param(page, l, t, w, id=f"{page[0]}-{l}-{t}-{w}")
         for w in WIDTHS for l in LOCALES for t in THEMES for page in PAGES]


def _snapshot(db) -> dict:
    """Lignes complètes (toutes colonnes) que `PATCH /clips/{id}` peut toucher : `clip` (state) et toutes les lignes
    `clip_metadata` du clip (chaque plateforme, créée au besoin)."""
    cur = db.execute("select * from clip where id = %s", (CLIP,))
    clip = dict(zip([c.name for c in cur.description], cur.fetchone()))
    cur = db.execute("select * from clip_metadata where clip_id = %s order by id", (CLIP,))
    cols = [c.name for c in cur.description]
    return {"clip": clip, "metadata": [dict(zip(cols, row)) for row in cur.fetchall()]}


def _restore(db, snap: dict) -> None:
    """Remet `clip` et `clip_metadata` du clip à l'identique (lignes ajoutées supprimées, lignes d'origine réécrites
    colonne par colonne, recréées avec leur id si elles ont disparu)."""
    with db.transaction():
        ids = [m["id"] for m in snap["metadata"]]
        db.execute("delete from clip_metadata where clip_id = %s and not (id = any(%s))", (CLIP, ids))
        for row in snap["metadata"]:
            cols = list(row)
            db.execute(sql.SQL("insert into clip_metadata ({}) values ({}) on conflict (id) do update set {}").format(
                sql.SQL(", ").join(map(sql.Identifier, cols)), sql.SQL(", ").join(sql.Placeholder() * len(cols)),
                sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(sql.Identifier(c)) for c in cols if c != "id")),
                list(row.values()))     # pas de colonne JSON ; hashtags : tableau, passé tel quel
        clip = {k: v for k, v in snap["clip"].items() if k != "id"}
        db.execute(sql.SQL("update clip set {} where id = %s").format(
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in clip)),
            [Jsonb(v) if c == "qa_report" and v is not None else v for c, v in clip.items()] + [CLIP])


@pytest.fixture(scope="module")
def long_title():
    """Titre TikTok de 120 caractères sans espace sur le clip testé ; tout ce que le PATCH peut toucher est remis à
    l'identique à la fin, et l'égalité complète est vérifiée."""
    with psycopg.connect(DB, autocommit=True) as db:
        before = _snapshot(db)
        try:
            api("PATCH", f"/clips/{CLIP}", {"metadata": {"tiktok": {"title": LONG_TITLE}}})
            assert api("GET", f"/clips/{CLIP}")["metadata"]["tiktok"]["title"] == LONG_TITLE
            yield LONG_TITLE
        finally:
            _restore(db, before)
            assert _snapshot(db) == before, "clip ou textes du clip différents après la matrice"


@pytest.fixture(scope="module")
def pages(long_title):
    """Deux pages réutilisées par toute la matrice : « public » (sans session) et « session » (propriétaire du clip)."""
    ARTIFACTS.mkdir(exist_ok=True)
    with account_owning_clip() as email, sync_playwright() as p:
        browser = p.chromium.launch()
        public = browser.new_context().new_page()
        logged = browser.new_context()
        logged.add_cookies([session_cookie(email)])
        session = logged.new_page()
        # notes de version d'une version sortie le jour même : marquées lues (fenêtre qui s'ouvrirait pendant les mesures)
        session.goto(f"{BASE}/fr")
        latest = session.request.get(f"{BASE}/backend/me/changelog").json()
        if latest.get("unseen") and latest.get("releases"):
            session.request.post(f"{BASE}/backend/me/changelog/seen", data={"version": latest["releases"][0]["version"]},
                                 headers={"Origin": BASE})
        yield {"public": public, "session": session}
        browser.close()


@pytest.mark.parametrize("entry, locale, theme, width", CASES)
def test_page(pages, entry, locale, theme, width):
    name, path_fr, path_en, need, ready = entry
    page = pages["public" if need == "public" else "session"]
    page.context.add_cookies([{"name": "theme", "value": theme, "url": BASE},
                              {"name": "NEXT_LOCALE", "value": locale, "url": BASE}])
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(color_scheme=theme)
    path = path_fr if locale == "fr" else path_en
    response = page.goto(f"{BASE}{path}", wait_until="load")
    assert response is not None and response.ok, f"{path} : {response and response.status}"
    assert page.url == f"{BASE}{path}", f"redirigé vers {page.url}"
    if ready:
        page.wait_for_selector(ready, state="visible", timeout=30000)
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
    settle(page)
    page.screenshot(path=ARTIFACTS / f"{name}-{locale}-{theme}-{width}.png", full_page=True)
    assert_no_overflow(page)
    assert_axe_clean(page)
