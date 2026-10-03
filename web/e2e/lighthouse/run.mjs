// Audit Lighthouse d'accessibilité : pages publiques et backoffice, fr/en, clair/sombre.
// Compte jetable rattaché à la vidéo du clip testé (rendue à son propriétaire et supprimé à la fin).
import { launch } from "chrome-launcher";
import lighthouse from "lighthouse";
import { execSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import net from "node:net";

// liens signés du stockage (http://localhost:9000, adresse vue par le navigateur de l'hôte) : relais vers minio
net.createServer((client) => {
  const upstream = net.connect(9000, "minio");
  client.pipe(upstream).pipe(client);
  client.on("error", () => upstream.destroy());
  upstream.on("error", () => client.destroy());
}).listen(9000, "127.0.0.1").unref();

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
  { locale: "fr", path: "/fr/app/settings?onglet=billing", auth: true },
  { locale: "en", path: "/en/app/billing/success", auth: true },
  { locale: "fr", path: "/fr/cgv", auth: false },
  { locale: "en", path: "/en/privacy", auth: false },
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

// Session CDP du navigateur (WebSocket de Node) : cookies, et lecture de la classe de <html> d'une page
async function cdpConnect(port) {
  const { webSocketDebuggerUrl } = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const ws = new WebSocket(webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) pending.get(msg.id)(msg);
  };
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const n = ++id;
    pending.set(n, (msg) => (msg.error ? reject(new Error(`${method} : ${msg.error.message}`)) : resolve(msg.result)));
    ws.send(JSON.stringify({ id: n, method, params, sessionId }));
  });
  return { send, close: () => ws.close() };
}

// Cookies posés par le protocole du navigateur (les en-têtes Cookie d'extraHeaders ne survivent pas aux redirections)
async function setCookies(port, cookies) {
  const cdp = await cdpConnect(port);
  try {
    await cdp.send("Storage.clearCookies");
    await cdp.send("Storage.setCookies", { cookies });
  } finally {
    cdp.close();
  }
}

// Ouvre la page avec les cookies déjà posés et rend si <html> porte la classe `dark`
async function htmlIsDark(port, url) {
  const cdp = await cdpConnect(port);
  try {
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
    await cdp.send("Page.enable", {}, sessionId);
    await cdp.send("Page.navigate", { url }, sessionId);
    for (let i = 0; i < 100; i++) {
      const r = await cdp.send("Runtime.evaluate",
        { expression: "document.readyState === 'complete' && location.href !== 'about:blank'", returnByValue: true }, sessionId);
      if (r.result.value) break;
      await new Promise((ok) => setTimeout(ok, 200));
    }
    const r = await cdp.send("Runtime.evaluate",
      { expression: "document.documentElement.classList.contains('dark')", returnByValue: true }, sessionId);
    await cdp.send("Target.closeTarget", { targetId });
    return r.result.value === true;
  } finally {
    cdp.close();
  }
}

const tag = randomBytes(4).toString("hex");
const email = `lh-${tag}@exemple.test`;
let videoId = null;
let previous = null;   // propriétaire d'avant (null : aucun)
let created = false;
let assigned = false;  // la vidéo est rattachée au compte jetable
let chrome = null;
let failure = null;
const rows = [];

// Nettoyage (fin normale, erreur, SIGINT/SIGTERM) : le compte n'est supprimé que si la vidéo a été rendue
async function doCleanup() {
  try {
    if (chrome) await chrome.kill();
  } catch (e) {
    console.error(`chrome : ${e.message}`);
  }
  if (!created) return;
  try {
    if (assigned) {
      await api("POST", "/admin/assign-owner", { email: previous, video_ids: [videoId] });
      assigned = false;
    }
  } catch (e) {
    console.error(`ÉCHEC de la restitution de la vidéo ${videoId} : ${e.message}`);
    console.error(`Compte jetable ${email} CONSERVÉ. Récupération à la main :`);
    console.error(`  clip assign-owner ${previous ?? "<propriétaire d'avant>"} --video ${videoId}`);
    console.error(`  puis supprimer le compte ${email} (DELETE /admin/users/${email} avec le jeton admin)`);
    process.exitCode = 1;
    return;
  }
  try {
    await api("DELETE", `/admin/users/${encodeURIComponent(email)}`).catch((e) => {
      if (!String(e.message).endsWith("HTTP 404")) throw e;   // jamais créé (interruption pendant l'inscription)
    });
    created = false;
  } catch (e) {
    console.error(`suppression du compte ${email} impossible : ${e.message}`);
    process.exitCode = 1;
  }
}

// Une seule exécution, attendue par tous les appelants (fin normale et signaux)
let cleanupPromise = null;
const cleanup = () => (cleanupPromise ??= doCleanup());

let stopping = false;
for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, async () => {
    if (stopping) return;
    stopping = true;
    console.error(`${sig} : nettoyage…`);
    await cleanup();
    process.exit(process.exitCode || 130);
  });
}

try {
  videoId = (await (await api("GET", `/clips/${CLIP}`)).json()).video_id;
  previous = (await (await api("GET", `/videos/${videoId}`)).json()).owner_email ?? null;
  console.log(`clip ${CLIP}, vidéo ${videoId}, propriétaire d'avant : ${previous ?? "(aucun)"}`);
  created = true;    // posés avant les requêtes : une interruption en cours de route déclenche le nettoyage
  await api("POST", "/auth/signup", { email, password: PASSWORD, username: `lh${tag}`, accept_terms: true }, { admin: false });
  await api("POST", `/admin/users/${encodeURIComponent(email)}/verify`);
  assigned = true;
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
      const dark = await htmlIsDark(chrome.port, `${BASE}${path}`);
      if (dark !== (theme === "dark")) {
        throw new Error(`${path} : thème ${theme} demandé mais <html> ${dark ? "porte" : "ne porte pas"} la classe dark`);
      }
      const { lhr } = await lighthouse(`${BASE}${path}`, {
        port: chrome.port,
        output: "json",
        logLevel: "error",
        onlyCategories: ["accessibility"],
        disableStorageReset: true,
        formFactor: "desktop",
        screenEmulation: { disabled: true },
      });
      const shown = new URL(lhr.finalDisplayedUrl);
      if (shown.pathname + shown.search !== path) {
        throw new Error(`${path} redirigée vers ${lhr.finalDisplayedUrl} (session ou page invalide)`);
      }
      const score = lhr.categories.accessibility.score;
      const contrast = lhr.audits["color-contrast"].score;
      const failing = Object.values(lhr.audits)
        .filter((a) => a.score === 0 && a.scoreDisplayMode === "binary")
        .map((a) => a.id);
      rows.push({
        page: path, langue: locale, theme, score, contraste: contrast === 1 ? "OK" : "ÉCHEC", themeVerifie: "OK",
        ok: score !== null && score >= MIN_SCORE && contrast === 1,
        echecs: failing.join(","),
      });
    }
  }
} catch (e) {
  failure = e;
} finally {
  await cleanup();
}

if (rows.length) console.table(rows.map(({ ok, ...r }) => r));
if (failure) {
  console.error(`Audit interrompu : ${failure.message}`);
  process.exit(1);
}
const bad = rows.filter((r) => !r.ok);
if (bad.length) {
  console.error(`${bad.length} ligne(s) sous ${MIN_SCORE} ou avec un contraste en échec`);
  process.exit(1);
}
if (process.exitCode) process.exit(process.exitCode);
console.log("Audit Lighthouse : tout est au-dessus du seuil, thème vérifié.");
