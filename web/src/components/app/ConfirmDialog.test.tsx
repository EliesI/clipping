import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import ConfirmDialog from "./ConfirmDialog";

afterEach(cleanup);
const base = { title: "Supprimer ?", description: "Irréversible", confirmLabel: "Supprimer", cancelLabel: "Annuler" };

it("confirme puis demande la fermeture", () => {
  const onConfirm = vi.fn(), onOpenChange = vi.fn();
  render(<ConfirmDialog {...base} open onOpenChange={onOpenChange} onConfirm={onConfirm} destructive />);
  expect(screen.getByRole("alertdialog", { name: "Supprimer ?" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Supprimer" }));
  expect(onConfirm).toHaveBeenCalledTimes(1);
});

it("annuler ne confirme pas", () => {
  const onConfirm = vi.fn(), onOpenChange = vi.fn();
  render(<ConfirmDialog {...base} open onOpenChange={onOpenChange} onConfirm={onConfirm} />);
  fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
  expect(onConfirm).not.toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("fermé : rien n'est rendu", () => {
  render(<ConfirmDialog {...base} open={false} onOpenChange={() => {}} onConfirm={() => {}} />);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});
