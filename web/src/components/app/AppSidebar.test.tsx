import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { TooltipProvider } from "@/components/ui/tooltip";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

const nav = vi.hoisted(() => ({ pathname: "/app/clips/[id]" }));
vi.mock("@/i18n/navigation", () => ({
  usePathname: () => nav.pathname,
  Link: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

import AppSidebar from "./AppSidebar";

afterEach(() => { cleanup(); nav.pathname = "/app/clips/[id]"; });

function renderSidebar(props: Partial<React.ComponentProps<typeof AppSidebar>> = {}, messages = fr, locale: "fr" | "en" = "fr") {
  return render(
    <NextIntlClientProvider locale={locale} messages={messages}>
      <TooltipProvider><AppSidebar productName="ClipFactory" {...props} /></TooltipProvider>
    </NextIntlClientProvider>);
}

it("une entrée « bientôt » n'est pas un lien : grisée, focusable, badge « Bientôt »", () => {
  renderSidebar();
  expect(screen.queryByRole("link", { name: /Campagnes/ })).toBeNull();
  const soon = screen.getByText("Campagnes").closest("[aria-disabled]") as HTMLElement;
  expect(soon.getAttribute("aria-disabled")).toBe("true");
  expect(soon.tabIndex).toBe(0);
  expect(soon.textContent).toContain("Bientôt");
});

it("l'entrée active porte aria-current=page, les autres non", () => {
  renderSidebar();
  expect(screen.getByRole("link", { name: /Mes clips/ }).getAttribute("aria-current")).toBe("page");
  expect(screen.getByRole("link", { name: /Tableau de bord/ }).getAttribute("aria-current")).toBeNull();
  nav.pathname = "/app";
  cleanup();
  renderSidebar();
  expect(screen.getByRole("link", { name: /Tableau de bord/ }).getAttribute("aria-current")).toBe("page");
});

it("groupes Principal et Compte, encart crédits, libellés anglais", () => {
  renderSidebar({}, en, "en");
  expect(screen.getByText("Main")).toBeTruthy();
  expect(screen.getByText("Account")).toBeTruthy();
  expect(screen.getByRole("link", { name: /My clips/ })).toBeTruthy();
  expect(screen.getByText(/beta: unlimited/)).toBeTruthy();
});

it("repliée : bouton de dépliage, libellés gardés pour les lecteurs d'écran", () => {
  const onToggle = vi.fn();
  renderSidebar({ collapsed: true, onToggle });
  expect(screen.getByRole("link", { name: /Mes clips/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Déplier la barre latérale" }));
  expect(onToggle).toHaveBeenCalled();
});

it("dans le tiroir : cliquer un lien referme le tiroir, pas de bouton de repli", () => {
  const onNavigate = vi.fn();
  renderSidebar({ onNavigate });
  expect(screen.queryByRole("button", { name: /barre latérale/ })).toBeNull();
  fireEvent.click(screen.getByRole("link", { name: /Tableau de bord/ }));
  expect(onNavigate).toHaveBeenCalled();
});
