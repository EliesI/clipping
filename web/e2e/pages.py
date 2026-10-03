"""Pages de la matrice responsive/accessibilité : (nom, chemin FR, chemin EN, besoin, prêt).
besoin : « public » (sans session), « session » (compte connecté), « clip » (compte propriétaire du clip testé).
prêt : sélecteur CSS attendu avant les vérifications (contenu chargé côté client), ou None."""
from helpers import CLIP

PAGES = [
    ("accueil", "/fr", "/en", "public", None),
    ("connexion", "/fr/connexion", "/en/login", "public", None),
    ("inscription", "/fr/inscription", "/en/signup", "public", None),
    ("tableau-de-bord", "/fr/app", "/en/app", "session", None),
    ("mes-clips", "/fr/app/clips", "/en/app/clips", "clip", None),
    ("mes-clips-a-revoir", "/fr/app/clips?etat=to_review", "/en/app/clips?etat=to_review", "clip", None),
    ("mes-clips-echec", "/fr/app/clips?etat=failed", "/en/app/clips?etat=failed", "clip", None),
    ("detail", f"/fr/app/clips/{CLIP}", f"/en/app/clips/{CLIP}", "clip", None),
    ("editeur", f"/fr/app/clips/{CLIP}/edit", f"/en/app/clips/{CLIP}/edit", "clip", "canvas.preview-frame"),
    ("parametres-profil", "/fr/app/settings?onglet=profile", "/en/app/settings?onglet=profile", "session", None),
    ("parametres-securite", "/fr/app/settings?onglet=security", "/en/app/settings?onglet=security", "session", None),
    ("parametres-apparence", "/fr/app/settings?onglet=appearance", "/en/app/settings?onglet=appearance", "session",
     None),
    ("aide", "/fr/app/help", "/en/app/help", "session", None),
    ("parametres-facturation", "/fr/app/settings?onglet=billing", "/en/app/settings?onglet=billing", "session", None),
    ("merci", "/fr/app/billing/success", "/en/app/billing/success", "session", '[role="status"]'),
]
