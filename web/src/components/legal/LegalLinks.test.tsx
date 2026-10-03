import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

import LegalLinks from "./LegalLinks";

afterEach(cleanup);

it.each([["fr", fr, ["Mentions légales", "CGU / CGV", "Confidentialité"]],
         ["en", en, ["Legal notice", "Terms", "Privacy"]]] as const)("trois liens légaux (%s)", (locale, messages, names) => {
  render(<NextIntlClientProvider locale={locale} messages={messages}><LegalLinks /></NextIntlClientProvider>);
  const links = screen.getAllByRole("link");
  expect(links.map((a) => a.textContent)).toEqual(names);
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/mentions-legales", "/cgv", "/confidentialite"]);
  expect(screen.getByRole("navigation").getAttribute("aria-label")).toBeTruthy();
});
