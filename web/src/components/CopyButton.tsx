"use client";
import { useEffect, useState } from "react";

const LABEL = { idle: "Copier", copied: "Copié", failed: "Échec" } as const;

export default function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<keyof typeof LABEL>("idle");
  useEffect(() => {
    if (state === "idle") return;
    const t = setTimeout(() => setState("idle"), 1500);
    return () => clearTimeout(t);
  }, [state]);
  return (
    <button type="button" className="copy-btn" onClick={async () => {
      try {
        // presse-papiers absent (page non sécurisée) ou refusé par le navigateur : on le signale
        await navigator.clipboard.writeText(text);
        setState("copied");
      } catch {
        setState("failed");
      }
    }}>{LABEL[state]}</button>
  );
}
