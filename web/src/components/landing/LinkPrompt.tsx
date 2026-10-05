"use client";
// Barre « Colle ton lien » (inspirée des invites de Lovable) : un exemple de lien s'écrit tout seul dans le champ,
// puces des sources, bouton « Créer ». On arrive sur l'ajout de vidéo avec le lien pré-rempli, en passant par
// l'inscription si besoin. `onAccent` : version posée sur l'encadré violet de l'appel final.
import { useEffect, useState, type FormEvent } from "react";
import { ArrowUp, FileVideo } from "lucide-react";
import { useReducedMotion } from "framer-motion";
import { useTranslations } from "next-intl";
import { useRouter } from "@/i18n/navigation";
import { cn } from "@/lib/utils";
import { TwitchLogo, YouTubeLogo } from "./BrandLogos";

const EXAMPLES = ["base", "twitch", "youtube"] as const;

/** Adresse d'arrivée : l'ajout de vidéo (lien pré-rempli), après l'inscription si on n'est pas connecté. */
export function promptTarget(signedIn: boolean, url: string) {
  const query: Record<string, string> = { ajouter: "1", ...(url ? { lien: url } : {}) };
  if (signedIn) return { pathname: "/app" as const, query };
  return { pathname: "/inscription" as const, query: { suite: `/app?${new URLSearchParams(query)}` } };
}

/** Texte de l'exemple qui s'écrit puis s'efface, en boucle (fixe si les animations sont réduites). */
function useTypedExample(examples: string[], reduced: boolean): string {
  const [state, setState] = useState({ i: 0, n: 0, back: false });
  useEffect(() => {
    if (reduced) return;
    const full = examples[state.i];
    const delay = state.back ? 14 : state.n === full.length ? 1700 : 32;
    const id = setTimeout(() => setState((s) => {
      if (!s.back && s.n < full.length) return { ...s, n: s.n + 1 };
      if (!s.back) return { ...s, back: true };
      if (s.n > 0) return { ...s, n: s.n - 1 };
      return { i: (s.i + 1) % examples.length, n: 0, back: false };
    }), delay);
    return () => clearTimeout(id);
  }, [state, examples, reduced]);
  return reduced ? examples[0] : examples[state.i].slice(0, state.n);
}

export default function LinkPrompt({ signedIn, onAccent = false, className }: {
  signedIn: boolean; onAccent?: boolean; className?: string;
}) {
  const t = useTranslations("landing.prompt");
  const router = useRouter();
  const reduced = !!useReducedMotion();
  const [url, setUrl] = useState("");
  const examples = EXAMPLES.map((k) => t(`examples.${k}`));
  const typed = useTypedExample(examples, reduced);
  const go = (value = url) => router.push(promptTarget(signedIn, value.trim()) as never);
  const submit = (e: FormEvent) => { e.preventDefault(); go(); };

  const chip = cn("inline-flex min-h-10 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition md:min-h-8",
    onAccent ? "border-current/30 text-current hover:border-current"
      : "border-border text-ink-muted hover:border-accent hover:text-ink");

  return (
    <form onSubmit={submit} role="search" aria-label={t("label")}
      className={cn("w-full rounded-lg border p-3 text-left shadow-soft sm:p-4",
        onAccent ? "border-current/30 bg-scrim text-white backdrop-blur-xl" : "border-border bg-surface", className)}>
      <label className="sr-only" htmlFor={onAccent ? "prompt-cta" : "prompt-hero"}>{t("label")}</label>
      <input id={onAccent ? "prompt-cta" : "prompt-hero"} type="url" inputMode="url" value={url}
        onChange={(e) => setUrl(e.target.value)} placeholder={typed || " "} autoComplete="off"
        className={cn("w-full bg-transparent px-1 py-2 text-base outline-none sm:text-lg",
          onAccent ? "placeholder:text-current placeholder:opacity-60" : "placeholder:text-ink-faint")} />
      <div className={cn("mt-2 flex flex-wrap items-center gap-2 border-t pt-3", onAccent ? "border-current/20" : "border-border")}>
        <button type="button" className={chip} onClick={() => go()}><YouTubeLogo className="size-4" />YouTube</button>
        <button type="button" className={chip} onClick={() => go()}><TwitchLogo className="size-4" />Twitch</button>
        <button type="button" className={chip} onClick={() => go("")}><FileVideo aria-hidden="true" className="size-4" />{t("file")}</button>
        <button type="submit"
          className="ml-auto inline-flex min-h-10 items-center gap-1.5 rounded-full bg-accent px-4 text-sm font-semibold text-white transition hover:bg-accent-hover focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2 focus-visible:ring-offset-canvas md:min-h-9">
          {t("create")}<ArrowUp aria-hidden="true" className="size-4" />
        </button>
      </div>
    </form>
  );
}
