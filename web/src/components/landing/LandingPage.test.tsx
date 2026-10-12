import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";
import type { Landing } from "@/lib/session";

const push = vi.fn();
vi.mock("@/i18n/navigation", () => ({
  useRouter: () => ({ push }),
  getPathname: ({ locale }: { href: string; locale: string }) => `/${locale}${locale === "fr" ? "/app/abonnement" : "/app/subscription"}`,
  Link: ({ href, children, ...rest }: { href: string | { pathname: string; query?: Record<string, string> };
    children: React.ReactNode }) =>
    <a href={typeof href === "string" ? href : `${href.pathname}${href.query ? `?${new URLSearchParams(href.query)}` : ""}`}
      {...rest}>{children}</a>,
}));

import LandingPage from "./LandingPage";
import { planKey } from "./Pricing";

afterEach(cleanup);

const PLANS: Landing["plans"] = [
  { key: "decouverte", name: "Découverte", price_eur: 10, clips: 30, hours: 4 },
  { key: "clippeur", name: "Clippeur", price_eur: 29, clips: 70, hours: 10, popular: true },
  { key: "pro", name: "Pro", price_eur: 59, clips: 145, hours: 20 },
];
const PACKS: NonNullable<Landing["packs"]> = [
  { key: "clips_20", price_eur: 9.99, clips: 20, popular: true }, { key: "hours_5", price_eur: 5.99, hours: 5 },
];
const DEMO: Landing["demo"] = [
  { id: 1, title: "Le pari", duration: 30 }, { id: 2, title: "La chute", duration: 40 },
  { id: 3, title: "Le final", duration: 25 }, { id: 4, title: "Le pari 2", duration: 20 },
  { id: 5, title: "Le dernier", duration: 20 }, { id: 6, title: "En trop", duration: 20 },
];

function view({ signedIn = false, demo = DEMO, plans = PLANS, locale = "fr" as "fr" | "en" } = {}) {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
      <LandingPage landing={{ demo, plans, packs: PACKS }} signedIn={signedIn} theme="system" />
    </NextIntlClientProvider>);
}

it("en-tête : mot-logo Clipy, Connexion et Créer un compte ; aucun sélecteur de langue", () => {
  view();
  const header = screen.getByRole("banner");
  expect(within(header).getByRole("link", { name: "Clipy" }).getAttribute("href")).toBe("/");
  expect(within(header).getByRole("link", { name: "Connexion" }).getAttribute("href")).toBe("/connexion");
  expect(within(header).getByRole("link", { name: "Créer un compte" }).getAttribute("href")).toBe("/inscription");
  expect(screen.queryByRole("button", { name: "Langue" })).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
});

it("héros : titre, nom du produit via BRAND, deux boutons", () => {
  view();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("clips verticaux");
  expect(screen.getByText(/Clipy repère les meilleurs moments/)).toBeTruthy();
  const main = screen.getByRole("main");
  expect(within(main).getAllByRole("link", { name: "Créer un compte" })[0].getAttribute("href")).toBe("/inscription");
  expect(within(main).getByRole("link", { name: "Voir comment ça marche" }).getAttribute("href")).toBe("#how");
  expect(document.getElementById("how")).not.toBeNull();
});

it("aperçu : carrousel de cinq clips de démo au plus, flèches et points", async () => {
  const { arrange, slot } = await import("./DemoCarousel");
  expect([0, 1, 2, 3, 4].map((i) => slot(i, 0, 5))).toEqual([0, 1, 2, -2, -1]);
  // le 1er au centre, le 2e à droite, le 3e à gauche, puis les extrémités
  const placed = arrange(["a", "b", "c", "d", "e"]);
  expect([0, 1, -1, 2, -2].map((o) => placed[(o + 5) % 5])).toEqual(["a", "b", "c", "d", "e"]);
  view();
  const preview = screen.getByRole("figure", { name: "Aperçu : exemples de clips générés" });
  expect(preview.querySelectorAll("video")).toHaveLength(5);
  expect(within(preview).queryByLabelText("En trop")).toBeNull();
  const dots = within(preview).getAllByRole("button", { name: /Afficher le clip/ });
  expect(dots).toHaveLength(5);
  expect(dots[0].getAttribute("aria-current")).toBe("true");
  fireEvent.click(within(preview).getByRole("button", { name: "Clip suivant" }));
  expect(dots[1].getAttribute("aria-current")).toBe("true");
});

it("barre « Colle ton lien » : vers l'ajout de vidéo, après l'inscription si besoin", async () => {
  const { promptTarget } = await import("./LinkPrompt");
  expect(promptTarget(true, "https://www.twitch.tv/videos/1"))
    .toEqual({ pathname: "/app", query: { ajouter: "1", lien: "https://www.twitch.tv/videos/1" } });
  expect(promptTarget(false, "")).toEqual({ pathname: "/inscription", query: { suite: "/app?ajouter=1" } });
  view();
  const form = screen.getAllByRole("search", { name: "Lien de ta vidéo" })[0];
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "https://youtu.be/x" } });
  fireEvent.submit(form);
  expect(push).toHaveBeenCalledWith({ pathname: "/inscription", query: { suite: "/app?ajouter=1&lien=https%3A%2F%2Fyoutu.be%2Fx" } });
});

it("aperçu sans clips (API muette) : cinq emplacements neutres", () => {
  view({ demo: [] });
  expect(screen.getAllByRole("img", { name: "Exemple de clip" })).toHaveLength(5);
  expect(document.querySelector("video")).toBeNull();
});

it("étapes et fonctionnalités", () => {
  view();
  const how = document.getElementById("how") as HTMLElement;
  expect(within(how).getAllByRole("listitem")).toHaveLength(3);
  const features = document.getElementById("features") as HTMLElement;
  expect(within(features).getAllByRole("heading", { level: 3 })).toHaveLength(6);
  expect(within(features).getByText("Bientôt")).toBeTruthy();
});

it("tarifs : trois cartes, celle marquée populaire mise en avant, prix, heures de rediff et clips, packs", () => {
  view();
  const pricing = document.getElementById("pricing") as HTMLElement;
  const cards = pricing.querySelectorAll('[data-slot="card"]');
  expect(cards).toHaveLength(3);
  expect([...cards].map((c) => c.hasAttribute("data-featured"))).toEqual([false, true, false]);
  expect(within(cards[1] as HTMLElement).getByText("Le plus populaire")).toBeTruthy();
  expect(within(cards[1] as HTMLElement).getByText("29 €")).toBeTruthy();
  expect(within(cards[1] as HTMLElement).getByText("10 h de rediff · 70 clips")).toBeTruthy();
  expect(within(cards[1] as HTMLElement).getByText("Jusqu'à 10 h de rediff analysées par mois")).toBeTruthy();
  expect(within(cards[0] as HTMLElement).getByText("10 €")).toBeTruthy();
  expect(within(cards[0] as HTMLElement).getByText("4 h de rediff · 30 clips")).toBeTruthy();
  const packs = within(pricing).getByRole("list", { name: "Packs" });
  expect(within(packs).getAllByRole("listitem").map((li) => li.textContent)).toEqual(
    ["+20 clips · 9,99 €", "+5 h de rediff · 5,99 €"]);
  const subscribe = within(pricing).getAllByRole("link", { name: "S'abonner" });
  expect(subscribe).toHaveLength(3);
  expect(subscribe[1].getAttribute("href"))
    .toBe("/inscription?suite=%2Ffr%2Fapp%2Fabonnement");
});

it("FAQ : accordéon, une réponse à la fois", () => {
  view();
  const faq = document.getElementById("faq") as HTMLElement;
  const q1 = within(faq).getByRole("button", { name: "Comment fonctionnent les formules ?" });
  const q2 = within(faq).getByRole("button", { name: "Les tarifs sont-ils définitifs ?" });
  expect(q1.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(q1);
  expect(q1.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(q2);
  expect(q1.getAttribute("aria-expanded")).toBe("false");
  expect(within(faq).getByText(/Clipy est en bêta/)).toBeTruthy();
});

it("connecté : accès aux clips à la place de la connexion", () => {
  view({ signedIn: true });
  const header = screen.getByRole("banner");
  expect(within(header).getByRole("link", { name: "Mes clips" }).getAttribute("href")).toBe("/app");
  expect(screen.queryByRole("link", { name: "Connexion" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Créer un compte" })).toBeNull();
  expect(screen.getAllByRole("link", { name: /Ouvrir mes clips/ }).length).toBeGreaterThan(0);
});

it("pied de page en colonnes, avec mention de l'année", () => {
  view();
  const footer = screen.getByRole("contentinfo");
  expect(within(footer).getByRole("link", { name: "Tarifs" }).getAttribute("href")).toBe("#pricing");
  expect(within(footer).getByText(`© ${new Date().getFullYear()} Clipy`)).toBeTruthy();
});

it("anglais : textes traduits et prix au format anglais", () => {
  view({ locale: "en" });
  expect(within(screen.getByRole("banner")).getByRole("link", { name: "Log in" })).toBeTruthy();
  expect(screen.getByText("€29")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Frequently asked questions" })).toBeTruthy();
});

it("composants de l'accueil : aucune couleur en dur, aucun overflow-x masqué", () => {
  const dir = path.dirname(new URL(import.meta.url).pathname);
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".tsx") && !x.endsWith(".test.tsx"))) {
    const src = readFileSync(path.join(dir, f), "utf8");
    expect(src, f).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(/);
    expect(src, f).not.toMatch(/overflow-x-hidden|overflow-x:\s*hidden/);
  }
});

it("anglais : noms des formules traduits, repli sur le nom de l'API sans traduction", () => {
  view({ locale: "en", plans: [...PLANS, { name: "Équipe XL", price_eur: 199, clips: 400, hours: 60 }] });
  const pricing = document.getElementById("pricing") as HTMLElement;
  const names = within(pricing).getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(names).toEqual(["Starter", "Creator", "Pro", "Équipe XL"]);
  expect(planKey("Découverte")).toBe("decouverte");
  expect(planKey("Équipe XL")).toBe("equipexl");
});

it("français : noms des formules inchangés", () => {
  view();
  const pricing = document.getElementById("pricing") as HTMLElement;
  expect(within(pricing).getAllByRole("heading", { level: 3 }).map((h) => h.textContent))
    .toEqual(["Découverte", "Clippeur", "Pro"]);
});

it("un seul contrôle de thème visible à la fois : en-tête à partir de sm, pied de page en dessous", () => {
  view();
  const header = document.querySelector('[data-theme-slot="header"]') as HTMLElement;
  const footer = document.querySelector('[data-theme-slot="footer"]') as HTMLElement;
  expect(header.className.split(" ")).toEqual(expect.arrayContaining(["hidden", "sm:inline-flex"]));
  expect(footer.className.split(" ")).toEqual(expect.arrayContaining(["inline-flex", "sm:hidden"]));
  expect(screen.getAllByRole("button", { name: "Thème" })).toHaveLength(2);
  expect(document.querySelectorAll("[data-theme-slot]")).toHaveLength(2);
});

it("textes justes : pas de publication directe promise, tarifs bêta indicatifs", () => {
  view();
  expect(screen.getByText(/tu télécharges tes clips, prêts à publier/)).toBeTruthy();
  expect(fr.landing.faq.items.beta.a).toContain("indicatifs");
  expect(en.landing.faq.items.beta.a).toContain("indicative");
  expect(JSON.stringify([fr.landing, en.landing])).not.toMatch(/prévenu|notified/);
});

it("tarifs, compte connecté : « S'abonner » ouvre Stripe Checkout", async () => {
  const api = await import("@/lib/api");
  const go = vi.spyOn(api.navigation, "go").mockImplementation(() => {});
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://checkout.stripe.test/cs_1" })));
  vi.stubGlobal("fetch", fetchMock);
  view({ signedIn: true });
  const pricing = document.getElementById("pricing") as HTMLElement;
  fireEvent.click(within(pricing).getAllByRole("button", { name: "S'abonner" })[2]);
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://checkout.stripe.test/cs_1"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing/checkout", expect.objectContaining({
    body: JSON.stringify({ plan: "pro" }) }));
  vi.unstubAllGlobals();
});
