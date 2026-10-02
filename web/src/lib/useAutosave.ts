"use client";
import { useEffect, useRef, useState } from "react";
import { ConflictError, ValidationError, saveMontage } from "./api";
import type { Montage } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "conflict" | "invalid" | "error";

/** Délais des nouvelles tentatives après une erreur passagère : 2 s, 4 s, 8 s… jusqu'à 30 s. */
const RETRY_FIRST = 2000, RETRY_MAX = 30000;

/**
 * Enregistre le montage 2 s après la dernière retouche. Rien n'est envoyé tant que le montage est celui
 * du dernier envoi ou d'ouverture (robuste à StrictMode ; un retour par « annuler » à l'ouverture est bien enregistré),
 * un seul PUT est en vol à la fois, et un conflit (409) est définitif.
 *
 * Aucune retouche perdue : après une erreur passagère (réseau, 500), l'envoi est retenté seul avec un délai
 * croissant (pas après un refus 422 : il faut une nouvelle retouche) ; la page masquée ou fermée envoie tout de
 * suite (keepalive) ; quitter la page pendant l'attente ou l'envoi demande confirmation.
 */
export function useAutosave(clipId: number, montage: Montage, initialVersion: number) {
  const [state, setState] = useState<SaveState>("idle");
  const [messages, setMessages] = useState<string[]>([]);
  const [shown, setShown] = useState(initialVersion);
  const [saved, setSaved] = useState(montage);   // dernier montage enregistré (au départ : celui d'ouverture)
  const latest = useRef(montage);         // dernier montage connu
  const sent = useRef(montage);           // dernier montage envoyé (au départ : celui d'ouverture, jamais renvoyé tel quel)
  const savedRef = useRef(montage);       // dernier montage accepté par l'API
  const version = useRef(initialVersion);
  const inFlight = useRef(false);
  const conflict = useRef(false);
  const failed = useRef(false);           // dernier envoi refusé ou en échec : pas d'enchaînement immédiat
  const retryDelay = useRef(0);
  const retryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const flush = useRef<(keepalive?: boolean) => Promise<void>>(async () => {});
  useEffect(() => {
    flush.current = async (keepalive = false) => {
      if (inFlight.current || conflict.current || latest.current === sent.current) return;
      clearTimeout(retryTimer.current);
      inFlight.current = true;
      const mine = latest.current, before = sent.current;
      sent.current = mine;
      setState("saving");
      try {
        version.current = (await saveMontage(clipId, version.current, mine, keepalive)).version;
        setShown(version.current);
        savedRef.current = mine;
        setSaved(mine);
        failed.current = false;
        retryDelay.current = 0;
        setState("saved"); setMessages([]);
      } catch (e) {
        failed.current = true;
        if (e instanceof ConflictError) { conflict.current = true; setState("conflict"); }
        else if (e instanceof ValidationError) { setState("invalid"); setMessages(e.messages); }
        else {
          // erreur passagère : le montage n'est pas enregistré, on le renverra (sauf s'il est revenu à `before`)
          if (sent.current === mine) sent.current = before;
          setState("error"); setMessages([String((e as Error).message)]);
          retryDelay.current = Math.min(RETRY_MAX, retryDelay.current ? retryDelay.current * 2 : RETRY_FIRST);
          retryTimer.current = setTimeout(() => { void flush.current(); }, retryDelay.current);
        }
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

  useEffect(() => {
    const unsaved = () => !conflict.current && (inFlight.current || latest.current !== savedRef.current);
    const onBeforeUnload = (ev: BeforeUnloadEvent) => {
      if (!unsaved()) return;
      ev.preventDefault();
      ev.returnValue = "";   // anciens navigateurs
    };
    const leave = () => { void flush.current(true); };
    const onVisibility = () => { if (document.visibilityState === "hidden") leave(); };
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("pagehide", leave);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("pagehide", leave);
      document.removeEventListener("visibilitychange", onVisibility);
      clearTimeout(retryTimer.current);
    };
  }, []);
  return { state, messages, version: shown, saved };
}
