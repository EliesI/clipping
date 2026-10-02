// Audit Lighthouse d'accessibilité : pages publiques et backoffice, fr/en, clair/sombre.
// Compte jetable rattaché à la vidéo du clip testé (rendue à son propriétaire et supprimé à la fin).
import { launch } from "chrome-launcher";
import lighthouse from "lighthouse";
import { execSync } from "node:child_process";
import { randomBytes } from "node:crypto";

const BASE = process.env.LH_BASE_URL ?? "http://web:3000";
const API = process.env.LH_API_URL ?? "http://api:8000";
const CLIP = Number(process.env.LH_CLIP_ID ?? 13);
const TOKEN = process.env.LH_ADMIN_TOKEN ?? "";
const PASSWORD = "motdepasse-lh";
const MIN_SCORE = 0.95;

if (!TOKEN) throw new Error("CF_ADMIN_TOKEN manquant dans .env");

const PAGES = [
  // `auth` : page du backoffice (session) ; les pages publiques s'auditent déconnecté (la connexion redirige sinon)
  { locale: "fr", path: "/fr", auth: false },
  { locale: "fr", path: "/fr/connexion", auth: false },
  { locale: "fr", path: "/fr/app", auth: true },
  { locale: "fr", path: `/fr/app/clips/${CLIP}/edit`, auth: true },
  { locale: "en", path: "/en", auth: false },
  { locale: "en", path: "/en/app", auth: true },
];
const THEMES = ["light", "dark"];

async function api(method, path, body, { admin = true } = {}) {
  const res = await fetch(`${API}${path}`, {
    method,
    headers: { "Content-Type": "application/json", ...(admin ? { "X-Admin-Token": TOKEN } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${method} ${path} : HTTP ${res.status}`);
  return res;
}

function chromePath() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const root = process.env.PLAYWRIGHT_BROWSERS_PATH ?? "/ms-playwright";
  return execSync(`find ${root} -path '*chromium-*' -name chrome -type f | head -n 1`).toString().trim();
}

async function sessionCookie(email) {
  const res = await api("POST", "/auth/login", { email, password: PASSWORD }, { admin: false });
  for (const header of res.headers.getSetCookie()) {
    const m = header.match(/^cf_session=([^;]+)/);
    if (m) return m[1];
  }
  throw new Error("pas de cookie de session à la connexion");
}

// Cookies posés par le protocole du navigateur (les en-têtes Cookie d'extraHeaders ne survivent pas aux redirections)
async function setCookies(port, cookies) {
  const { webSocketDebuggerUrl } = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const ws = new WebSocket(webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  const answer = new Promise((resolve) => { ws.onmessage = (m) => resolve(JSON.parse(m.data)); });
  ws.send(JSON.stringify({ id: 1, method: "Storage.clearCookies", params: {} }));
  await answer;
  const done = new Promise((resolve) => { ws.onmessage = (m) => resolve(JSON.parse(m.data)); });
  ws.send(JSON.stringify({ id: 2, method: "Storage.setCookies", params: { cookies } }));
  const res = await done;
  ws.close();
  if (res.error) throw new Error(`setCookies : ${res.error.message}`);
}

const tag = randomBytes(4).toString("hex");
const email = `lh-${tag}@exemple.test`;
let videoId = null;
let previous = null;
let created = false;
let chrome = null;
const rows = [];

try {
  videoId = (await (await api("GET", `/clips/${CLIP}`)).json()).video_id;
  previous = (await (await api("GET", `/videos/${videoId}`)).json()).owner_email;
  console.log(`clip ${CLIP}, vidéo ${videoId}, propriétaire d'avant : ${previous}`);
  await api("POST", "/auth/signup", { email, password: PASSWORD, username: `lh${tag}` }, { admin: false });
  created = true;
  await api("POST", "/admin/assign-owner", { email, video_ids: [videoId] });
  const session = await sessionCookie(email);

  chrome = await launch({
    chromePath: chromePath(),
    chromeFlags: ["--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
  });

  for (const { locale, path, auth } of PAGES) {
    for (const theme of THEMES) {
      const host = new URL(BASE).hostname;
      await setCookies(chrome.port, [
        ...(auth ? [{ name: "cf_session", value: session, domain: host, path: "/", httpOnly: true, sameSite: "Lax" }] : []),
        { name: "theme", value: theme, domain: host, path: "/" },
        { name: "NEXT_LOCALE", value: locale, domain: host, path: "/" },
      ]);
      const { lhr } = await lighthouse(`${BASE}${path}`, {
        port: chrome.port,
        output: "json",
        logLevel: "error",
        onlyCategories: ["accessibility"],
        disableStorageReset: true,
        formFactor: "desktop",
        screenEmulation: { disabled: true },
      });
      if (new URL(lhr.finalDisplayedUrl).pathname !== path) {
        throw new Error(`${path} redirigée vers ${lhr.finalDisplayedUrl} (session ou page invalide)`);
      }
      const score = lhr.categories.accessibility.score;
      const contrast = lhr.audits["color-contrast"].score;
      const failing = Object.values(lhr.audits)
        .filter((a) => a.score === 0 && a.scoreDisplayMode === "binary")
        .map((a) => a.id);
      rows.push({
        page: path, langue: locale, theme, score, contraste: contrast === 1 ? "OK" : "ÉCHEC",
        ok: score !== null && score >= MIN_SCORE && contrast === 1,
        echecs: failing.join(","),
      });
    }
  }
} finally {
  try {
    if (chrome) await chrome.kill();
  } finally {
    try {
      if (videoId !== null && previous && created) {
        await api("POST", "/admin/assign-owner", { email: previous, video_ids: [videoId] });
      }
    } finally {
      if (created) await api("DELETE", `/admin/users/${encodeURIComponent(email)}`).catch((e) => console.error(e.message));
    }
  }
}

console.table(rows.map(({ ok, ...r }) => r));
const bad = rows.filter((r) => !r.ok);
if (bad.length) {
  console.error(`${bad.length} ligne(s) sous ${MIN_SCORE} ou avec un contraste en échec`);
  process.exit(1);
}
console.log("Audit Lighthouse : tout est au-dessus du seuil.");
