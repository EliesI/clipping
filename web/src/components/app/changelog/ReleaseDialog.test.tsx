import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import ReleaseDialog from "./ReleaseDialog";

const markSeen = vi.fn().mockResolvedValue(undefined);
vi.mock("@/lib/changelog", () => ({ markSeen: (v: string) => markSeen(v) }));
vi.mock("@/i18n/navigation", () => ({
  Link: ({ children, onClick }: { children: React.ReactNode; onClick?: () => void }) => <a href="#" onClick={onClick}>{children}</a>,
}));

afterEach(cleanup);

const RELEASE = { version: "0.1.0", date: "2026-10-06", title: "Une note pour chaque moment", items: ["Potentiel sur 100"] };

it("montre la dernière version et la marque comme vue à la fermeture", () => {
  render(<NextIntlClientProvider locale="fr" messages={fr}><ReleaseDialog release={RELEASE} /></NextIntlClientProvider>);
  expect(screen.getByRole("dialog").textContent).toContain("Une note pour chaque moment");
  expect(screen.getByRole("dialog").textContent).toContain("Potentiel sur 100");
  fireEvent.click(screen.getByRole("button", { name: "J'ai compris" }));
  expect(markSeen).toHaveBeenCalledWith("0.1.0");
  expect(screen.queryByRole("dialog")).toBeNull();
});
