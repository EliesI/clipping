"use client";
import { useEffect, useRef, useState } from "react";
import { ConflictError, ValidationError, saveMontage } from "./api";
import type { Montage } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "conflict" | "invalid" | "error";

/** Enregistre le montage 2 s après la dernière retouche (jamais à l'ouverture, plus après un conflit). */
export function useAutosave(clipId: number, montage: Montage, initialVersion: number) {
  const [state, setState] = useState<SaveState>("idle");
  const [messages, setMessages] = useState<string[]>([]);
  const version = useRef(initialVersion);
  const [shown, setShown] = useState(initialVersion);
  const first = useRef(true);
  const conflict = useRef(false);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (conflict.current) return;
    const timer = setTimeout(async () => {
      setState("saving");
      try {
        version.current = (await saveMontage(clipId, version.current, montage)).version;
        setShown(version.current);
        setState("saved"); setMessages([]);
      } catch (e) {
        if (e instanceof ConflictError) { conflict.current = true; setState("conflict"); }
        else if (e instanceof ValidationError) { setState("invalid"); setMessages(e.messages); }
        else { setState("error"); setMessages([String((e as Error).message)]); }
      }
    }, 2000);
    return () => clearTimeout(timer);
  }, [montage, clipId]);
  return { state, messages, version: shown };
}
