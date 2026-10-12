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
    # fiche d'un clip : panneau de la liste (l'ancienne adresse /clips/<id> y redirige)
    ("detail", f"/fr/app/clips?clip={CLIP}", f"/en/app/clips?clip={CLIP}", "clip", "[role=dialog]"),
    ("editeur", f"/fr/app/clips/{CLIP}/edit", f"/en/app/clips/{CLIP}/edit", "clip", "canvas.preview-frame"),
    ("parametres-profil", "/fr/app/settings?onglet=profile", "/en/app/settings?onglet=profile", "session", None),
    ("parametres-securite", "/fr/app/settings?onglet=security", "/en/app/settings?onglet=security", "session", None),
    ("parametres-apparence", "/fr/app/settings?onglet=appearance", "/en/app/settings?onglet=appearance", "session",
     None),
    ("aide", "/fr/app/help", "/en/app/help", "session", None),
    ("abonnement", "/fr/app/abonnement", "/en/app/subscription", "session", None),
    ("mentions-legales", "/fr/mentions-legales", "/en/legal-notice", "public", None),
    ("cgv", "/fr/cgv", "/en/terms", "public", None),
    ("confidentialite", "/fr/confidentialite", "/en/privacy", "public", None),
    ("mot-de-passe-oublie", "/fr/mot-de-passe-oublie", "/en/forgot-password", "public", None),
    ("nouveau-mot-de-passe", "/fr/nouveau-mot-de-passe?jeton=lien-e2e-invalide",
     "/en/reset-password?jeton=lien-e2e-invalide", "public", None),
    ("confirmer-email", "/fr/confirmer-email?jeton=lien-e2e-invalide", "/en/confirm-email?jeton=lien-e2e-invalide",
     "public", "[data-state='error']"),
    ("parametres-notifications", "/fr/app/settings?onglet=notifications", "/en/app/settings?onglet=notifications",
     "session", None),
    ("parametres-compte", "/fr/app/settings?onglet=account", "/en/app/settings?onglet=account", "session", None),
    ("merci", "/fr/app/billing/success", "/en/app/billing/success", "session", '[role="status"]'),
]
