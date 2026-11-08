"use client";
// Page publique « copier la description » : un grand bouton pensé pour le téléphone.
import { useState } from "react";
import { Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function CopyCaption({ caption, label, done }: { caption: string; label: string; done: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(caption);
      setCopied(true);
    } catch { /* presse-papiers refusé : le texte reste sélectionnable */ }
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="whitespace-pre-wrap rounded-lg border border-border bg-surface p-4 text-ink select-all">{caption}</p>
      <Button type="button" size="lg" onClick={() => { void copy(); }}>
        <Copy aria-hidden="true" />{label}
      </Button>
      <p role="status" className="min-h-5 text-center text-sm text-success-ink">{copied ? done : ""}</p>
    </div>
  );
}
