"use client";
// Page des notes de version : l'ouvrir marque la dernière version comme vue (plus de fenêtre sur le tableau de bord).
import { useEffect } from "react";
import { markSeen } from "@/lib/changelog";

export default function MarkSeen({ version }: { version: string }) {
  useEffect(() => { void markSeen(version); }, [version]);
  return null;
}
