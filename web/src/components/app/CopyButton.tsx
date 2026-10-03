"use client";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";

type State = "idle" | "copied" | "failed";

export default function CopyButton({ text, labels }: { text: string; labels: { copy: string; copied: string; failed: string } }) {
  const [state, setState] = useState<State>("idle");
  useEffect(() => {
    if (state === "idle") return;
    const t = setTimeout(() => setState("idle"), 1500);
    return () => clearTimeout(t);
  }, [state]);
  const label = { idle: labels.copy, copied: labels.copied, failed: labels.failed }[state];
  return (
    <Button type="button" variant="outline" size="sm" onClick={async () => {
      try {
        // presse-papiers absent (page non sécurisée) ou refusé par le navigateur : on le signale
        await navigator.clipboard.writeText(text);
        setState("copied");
      } catch {
        setState("failed");
      }
    }}>{label}</Button>
  );
}
