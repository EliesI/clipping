"use client";
import { useEffect, useRef, useState } from "react";
import { ConflictError, ValidationError, saveMontage } from "./api";
import type { Montage } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "conflict" | "invalid" | "error";

/**
 * Enregistre le montage 2 s après la dernière retouche. Rien n'est envoyé tant que le montage est celui
 * d'ouverture (robuste à StrictMode), un seul PUT est en vol à la fois, et un conflit (409) est définitif.
 */
export function useAutosave(clipId: number, montage: Montage, initialVersion: number) {
  const [state, setState] = useState<SaveState>("idle");
  const [messages, setMessages] = useState<string[]>([]);
  const [shown, setShown] = useState(initialVersion);
  const initial = useRef(montage);        // montage d'ouverture : ne jamais l'enregistrer tel quel
  const latest = useRef(montage);         // dernier montage connu
  const sent = useRef(montage);           // dernier montage envoyé (ou d'ouverture)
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
    if (montage === initial.current || conflict.current) return;
    const timer = setTimeout(() => { void flush.current(); }, 2000);
    return () => clearTimeout(timer);
  }, [montage]);
  return { state, messages, version: shown };
}
