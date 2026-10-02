"use client";
import { useEffect, useState } from "react";

export default function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(t);
  }, [copied]);
  return (
    <button type="button" className="copy-btn" onClick={async () => {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    }}>{copied ? "Copié" : "Copier"}</button>
  );
}
