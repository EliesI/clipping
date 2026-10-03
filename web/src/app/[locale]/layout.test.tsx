import { expect, it, vi } from "vitest";
import { isValidElement, type ReactElement } from "react";

const jar = vi.hoisted(() => ({ cookies: {} as Record<string, string> }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (k: string) => (k in jar.cookies ? { value: jar.cookies[k] } : undefined) }),
}));
vi.mock("next-intl/server", () => ({ setRequestLocale: () => undefined, getTranslations: async () => (k: string) => k }));
vi.mock("next-intl", () => ({ hasLocale: (l: string[], x: string) => l.includes(x), NextIntlClientProvider: (p: object) => p }));
vi.mock("@/lib/fonts", () => ({ FONT_VARIABLES: "f-inter f-grotesk f-brand" }));
vi.mock("@/components/ui/sonner", () => ({ Toaster: () => null }));
vi.mock("@/components/app/ThemeSync", () => ({ default: () => null }));
vi.mock("../globals.css", () => ({}));

import LocaleLayout, { generateMetadata } from "./layout";
import { BRAND } from "@/config/brand";

async function html(theme?: string) {
  jar.cookies = theme ? { theme } : {};
  const el = (await LocaleLayout({ children: null, params: Promise.resolve({ locale: "fr" }) })) as ReactElement<{ className: string }>;
  expect(isValidElement(el)).toBe(true);
  return el.props.className.split(/\s+/);
}

it("cookie theme=dark : <html> porte la classe dark dès le rendu serveur (un changement de langue la garde)", async () => {
  expect(await html("dark")).toContain("dark");
});

it("clair, système ou sans cookie : pas de classe dark côté serveur (le script s'en charge pour « système »)", async () => {
  for (const t of ["light", "system", undefined]) expect(await html(t)).not.toContain("dark");
});

it("polices posées sur <html>", async () => {
  expect(await html()).toEqual(expect.arrayContaining(["f-inter", "f-grotesk", "f-brand"]));
});

it("titre des pages : nom de la marque de config/brand.ts ; noindex hors prod", async () => {
  vi.stubEnv("CF_ENV", "prod");
  expect(await generateMetadata({ params: Promise.resolve({ locale: "fr" }) })).toMatchObject({ title: { template: `%s · ${BRAND.name}`, default: BRAND.name } });
  vi.stubEnv("CF_ENV", "local");
  expect(await generateMetadata({ params: Promise.resolve({ locale: "fr" }) })).toMatchObject({ robots: { index: false, follow: false } });
  vi.unstubAllEnvs();
});

it("aperçu des liens : adresse du site (SITE_URL, localhost par défaut), URL canonique, langue et carte Twitter", async () => {
  vi.stubEnv("SITE_URL", "https://www.clipy.fr");
  const m = await generateMetadata({ params: Promise.resolve({ locale: "en" }) });
  expect(String(m.metadataBase)).toBe("https://www.clipy.fr/");
  expect(m.alternates?.canonical).toBe("/en");
  expect(m.openGraph).toMatchObject({ siteName: BRAND.name, locale: "en_US", type: "website", url: "/en" });
  expect(m.twitter).toMatchObject({ card: "summary_large_image" });
  vi.unstubAllEnvs();
});
