import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

import NotFound from "./not-found";

afterEach(cleanup);

it.each([["fr", fr, "Page introuvable", "Retour à l'accueil"], ["en", en, "Page not found", "Back to home"]] as const)(
  "404 traduite (%s), sans <html> imbriqué, avec lien vers l'accueil", (locale, messages, title, back) => {
    const { container } = render(
      <NextIntlClientProvider locale={locale} messages={messages}><NotFound /></NextIntlClientProvider>);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(title);
    expect(screen.getByRole("link", { name: back }).getAttribute("href")).toBe("/");
    expect(container.querySelector("html, body")).toBeNull();
  });
