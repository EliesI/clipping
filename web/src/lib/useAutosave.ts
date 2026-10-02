"use client";
import { useEffect, useRef, useState } from "react";
import { ConflictError, ValidationError, saveMontage } from "./api";
import type { Montage } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "conflict" | "invalid" | "error";

/**
 * Enregistre le montage 2 s après la dernière retouche. Rien n'est envoyé tant que le montage est celui
 * du dernier envoi ou d'ouverture (robuste à StrictMode ; un retour par « annuler » à l'ouverture est bien enregistré), un seul PUT est en vol à la fois, et un conflit (409) est définitif.
 */
export function useAutosave(clipId: number, montage: Montage, initialVersion: number) {
  const [state, setState] = useState<SaveState>("idle");
  const [messages, setMessages] = useState<string[]>([]);
  const [shown, setShown] = useState(initialVersion);
  const [saved, setSaved] = useState(montage);   // dernier montage enregistré (au départ : celui d'ouverture)
  const latest = useRef(montage);         // dernier montage connu
  const sent = useRef(montage);           // dernier montage envoyé (au départ : celui d'ouverture, jamais renvoyé tel quel)
  const version = useRef(initialVersion);
  const inFlight = useRef(false);
  const conflict = useRef(false);
  const failed = useRef(false);           // dernier envoi refusé : on attend une nouvelle retouche

  const flush = useRef<() => Promise<void>>(async () => {});
  useEffect(() => {
    flush.current = async () => {
      if (inFlight.current || conflict.current || latest.current === sent.current) return;
      inFlight.current = true;
      const mine = latest.current;
      sent.current = mine;
      setState("saving");
      try {
        version.current = (await saveMontage(clipId, version.current, mine)).version;
        setShown(version.current);
        setSaved(mine);
        failed.current = false;
        setState("saved"); setMessages([]);
      } catch (e) {
        failed.current = true;
        if (e instanceof ConflictError) { conflict.current = true; setState("conflict"); }
        else if (e instanceof ValidationError) { setState("invalid"); setMessages(e.messages); }
        else { setState("error"); setMessages([String((e as Error).message)]); }
      } finally {
        inFlight.current = false;
      }
      if (!failed.current) await flush.current();   // retouche arrivée pendant le PUT : on enchaîne
    };
  }, [clipId]);

  useEffect(() => {
    latest.current = montage;
    if (conflict.current) return;
    const timer = setTimeout(() => { void flush.current(); }, 2000);
    return () => clearTimeout(timer);
  }, [montage]);
  return { state, messages, version: shown, saved };
}
