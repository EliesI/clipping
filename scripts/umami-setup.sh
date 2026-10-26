#!/usr/bin/env bash
# Installation d'Umami (une fois, sur le VPS, dans /srv/clipy, après le premier déploiement qui le démarre) : crée le
# site avec l'identifiant de web/src/lib/stats.ts et remplace le mot de passe par défaut (admin / umami) par un mot
# de passe aléatoire, écrit dans /srv/clipy/umami-admin.txt (lisible par clipy seul) ; rien n'est affiché.
set -euo pipefail
cd "$(dirname "$0")/.."
SITE_ID="${SITE_ID:?SITE_ID manquant (web/src/lib/stats.ts)}"
OUT=umami-admin.txt
dc() { docker compose --env-file .env --env-file .env.prod -f compose.prod.yaml "$@"; }
[ -f "$OUT" ] && { echo "déjà installé ($OUT existe)"; exit 0; }
PW=$(openssl rand -base64 24 | tr -d '/+=' | head -c 24)
# fichier écrit avant le changement de mot de passe (jamais d'accès perdu), retiré si l'installation échoue
umask 077
printf 'Tableau de bord : https://stats.clipy.fr\nutilisateur : admin\nmot de passe : %s\n' "$PW" > "$OUT"
trap '[ $? -eq 0 ] || rm -f "$OUT"' EXIT
dc exec -T -e PW="$PW" -e SITE_ID="$SITE_ID" umami node -e '
const api = (p, body, token) => fetch("http://localhost:3000/api" + p, {
  method: body ? "POST" : "GET",
  headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
  body: body ? JSON.stringify(body) : undefined,
}).then(async (r) => { if (!r.ok) throw new Error(p + " : HTTP " + r.status); return r.json(); });
(async () => {
  for (let i = 0; i < 30; i++) {
    try { await fetch("http://localhost:3000/api/heartbeat"); break; } catch { await new Promise((r) => setTimeout(r, 2000)); }
  }
  const { token } = await api("/auth/login", { username: "admin", password: "umami" });
  const { data } = await api("/websites", null, token);
  if (!data.some((w) => w.id === process.env.SITE_ID))
    await api("/websites", { id: process.env.SITE_ID, name: "Clipy", domain: "www.clipy.fr" }, token);
  const site = await api("/websites/" + process.env.SITE_ID, null, token);
  if (site.id !== process.env.SITE_ID) throw new Error("identifiant du site non retenu : " + site.id);
  await api("/me/password", { currentPassword: "umami", newPassword: process.env.PW }, token);
  console.log("site Clipy créé, mot de passe changé");
})().catch((e) => { console.error(e.message); process.exit(1); });
'
echo "identifiants dans /srv/clipy/$OUT"
