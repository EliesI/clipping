import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import CopyButton from "./CopyButton";

const labels = { copy: "Copier", copied: "Copié", failed: "Échec" };

afterEach(() => { cleanup(); vi.useRealTimers(); });

it("copie le texte et affiche « Copié » un moment", async () => {
  vi.useFakeTimers();
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  render(<CopyButton text="#a #b" labels={labels} />);
  await act(async () => { fireEvent.click(screen.getByRole("button")); });
  expect(writeText).toHaveBeenCalledWith("#a #b");
  expect(screen.getByRole("button").textContent).toBe("Copié");
  act(() => { vi.advanceTimersByTime(1600); });
  expect(screen.getByRole("button").textContent).toBe("Copier");
});

it.each([
  ["le presse-papiers refuse", () => ({ writeText: vi.fn().mockRejectedValue(new Error("refusé")) })],
  ["le presse-papiers est absent", () => undefined],
])("affiche « Échec » un moment quand %s", async (_, clipboard) => {
  vi.useFakeTimers();
  Object.defineProperty(navigator, "clipboard", { value: clipboard(), configurable: true });
  render(<CopyButton text="x" labels={labels} />);
  await act(async () => { fireEvent.click(screen.getByRole("button")); });
  expect(screen.getByRole("button").textContent).toBe("Échec");
  act(() => { vi.advanceTimersByTime(1600); });
  expect(screen.getByRole("button").textContent).toBe("Copier");
});
