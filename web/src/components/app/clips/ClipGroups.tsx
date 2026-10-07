"use client";
import { useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown } from "lucide-react";
import ClipCard from "@/components/app/ClipCard";
import ClipDialog from "./ClipDialog";
import { formatDuration } from "@/lib/backoffice";
import type { ClipGroup } from "@/lib/clips";
import { cn } from "@/lib/utils";

const KEY = "clipy.clips.folded";
const OLD_MS = 30 * 24 * 3600 * 1000;

function readStored(): string {
  try {
    return localStorage.getItem(KEY) ?? "{}";
  } catch {
    return "{}";                   // navigation privée, stockage bloqué : rien de mémorisé
  }
}

function parse(raw: string): Record<string, boolean> {
  try {
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

const noSubscribe = () => () => {};

/** Sections de « Mes clips », une par vidéo d'origine : sommaire, en-tête repliable (mémorisé dans le navigateur ;
 *  plus de 30 jours : replié par défaut), grille des clips rendus, résumé des passages en préparation ou sans clip. */
export default function ClipGroups({ groups, statusLabels, now, openClip = null }: {
  groups: ClipGroup[]; statusLabels: Record<string, string>; now: number;   // `now` : heure du rendu serveur
  openClip?: number | null;   // ?clip=… : détail ouvert à l'arrivée (anciens liens /app/clips/<id>)
}) {
  const t = useTranslations("clips");
  const tq = useTranslations("scoring");
  // ordre des clips dans chaque section : potentiel (par défaut) ou minutage dans la vidéo d'origine
  const [order, setOrder] = useState<"score" | "time">("score");
  // clip ouvert en fenêtre, reflété dans l'adresse (?clip=…) pour le partager ou recharger la page
  const [opened, setOpened] = useState<number | null>(openClip);
  function open(id: number | null) {
    setOpened(id);
    const url = new URL(window.location.href);
    if (id === null) url.searchParams.delete("clip"); else url.searchParams.set("clip", String(id));
    window.history.replaceState(window.history.state, "", url);
  }
  const sorted = (g: ClipGroup) => order === "time" ? g.clips
    : [...g.clips].sort((a, b) => (b.potential ?? -1) - (a.potential ?? -1) || (a.at_s ?? 0) - (b.at_s ?? 0));
  // replis mémorisés dans le navigateur (lus après l'hydratation : le serveur n'en sait rien) et choix de la visite
  const stored = useSyncExternalStore(noSubscribe, readStored, () => "{}");
  const [changed, setChanged] = useState<Record<string, boolean>>({});
  const folded = { ...parse(stored), ...changed };
  const isFolded = (g: ClipGroup) => folded[g.id] ?? now - new Date(g.created_at).getTime() > OLD_MS;
  function toggle(g: ClipGroup) {
    const next = { ...folded, [g.id]: !isFolded(g) };
    setChanged(next);
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* non mémorisé */ }
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="flex justify-end">
        <select aria-label={t("sortBy")} value={order} onChange={(e) => setOrder(e.target.value as "score" | "time")}
          className="min-h-9 rounded-md border border-border-strong bg-canvas px-2 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus">
          <option value="score">{t("sortScore")}</option>
          <option value="time">{t("sortTime")}</option>
        </select>
      </div>
      {groups.length > 1 && (
        <nav aria-label={t("toc")} data-scroll-x className="scrollbar-none -mx-4 overflow-x-auto px-4 md:mx-0 md:px-0">
          <ul className="flex w-max gap-2">
            {groups.map((g) => (
              <li key={g.id}>
                <a href={`#source-${g.id}`} className="inline-flex max-w-64 min-h-9 items-center gap-2 rounded-full border border-border bg-surface px-3 text-sm text-ink-muted outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-focus">
                  <span className="truncate">{g.title ?? t("video", { id: g.id })}</span>
                  <span className="shrink-0 tabular-nums">{g.clips.length}</span>
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      {groups.map((g) => {
        const closed = isFolded(g);
        const notes = [
          g.preparing ? t("preparing", { count: g.preparing }) : null,
          g.empty ? t("emptyPassages", { count: g.empty }) : null,
        ].filter(Boolean);
        return (
          <section key={g.id} id={`source-${g.id}`} aria-labelledby={`source-title-${g.id}`}
            className="flex scroll-mt-20 flex-col gap-3 border-t border-border pt-4">
            <button type="button" onClick={() => toggle(g)} aria-expanded={!closed}
              className="flex min-w-0 items-start justify-between gap-3 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-focus">
              <span className="min-w-0">
                <span id={`source-title-${g.id}`} className="block font-heading text-base font-semibold break-words text-ink">
                  {g.title ?? t("video", { id: g.id })}
                </span>
                <span className="mt-0.5 block text-sm break-words text-ink-muted">
                  {[g.channel, formatDuration(g.duration_s), t("clipCount", { count: g.clips.length }), ...notes]
                    .filter(Boolean).join(" · ")}
                </span>
              </span>
              <ChevronDown aria-hidden="true" className={cn("mt-1 size-5 shrink-0 text-ink-muted transition-transform", closed && "-rotate-90")} />
            </button>
            {!closed && g.clips.length > 0 && (
              <div className="grid grid-cols-2 gap-3 @md/main:grid-cols-3 @xl/main:grid-cols-4 @4xl/main:grid-cols-5 @6xl/main:grid-cols-6 md:gap-4">
                {sorted(g).map((c) => (
                  <ClipCard key={c.id} clip={c} href={{ pathname: "/app/clips/[id]", params: { id: c.id } }}
                    labels={{ edited: t("edited"), status: statusLabels[c.status] ?? c.status,
                      potential: c.potential != null ? `${tq("potential")} ${tq("outOf", { value: c.potential })}` : undefined }}
                    at={c.at_s !== null ? formatDuration(c.at_s) : undefined} onOpen={() => open(c.id)} />
                ))}
              </div>
            )}
          </section>
        );
      })}
      <ClipDialog clipId={opened} onClose={() => open(null)} />
    </div>
  );
}
