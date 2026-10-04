"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Loader2, Plus, Trash2 } from "lucide-react";
import PageHeader from "@/components/app/PageHeader";
import SearchWait from "@/components/app/progress/SearchWait";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Link, useRouter } from "@/i18n/navigation";
import { type Balance, fetchBalance } from "@/lib/billing";
import { formatTimecode, parseTimecode } from "@/lib/timecode";
import { AddVideoError, chooseMoments, fetchMoments, type MomentsPage } from "@/lib/videos";

const POLL_MS = 15_000;
type Extra = { start_s: number; end_s: number };

/** Écran de choix : attente de la recherche (rafraîchie toutes les 10 s), puis moments proposés (pré-cochés),
 *  passages ajoutés à la main, total en crédits et création des clips. */
export default function MomentPicker({ videoId, initial }: { videoId: number; initial: MomentsPage | null }) {
  const t = useTranslations("moments");
  const router = useRouter();
  const [page, setPage] = useState<MomentsPage | null>(initial);
  const [failed, setFailed] = useState(false);
  const [checked, setChecked] = useState<Set<number>>(
    () => new Set(initial?.state === "choosing" ? initial.moments.filter((m) => m.prechecked).map((m) => m.id) : []));
  const [extra, setExtra] = useState<Extra[]>([]);
  const [startText, setStartText] = useState("");
  const [endText, setEndText] = useState("");
  const [extraError, setExtraError] = useState<string | null>(null);
  const [balance, setBalance] = useState<Balance | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const p = await fetchMoments(videoId);
      setPage((old) => {
        if (old?.state !== "choosing" && p.state === "choosing") setChecked(new Set(p.moments.filter((m) => m.prechecked).map((m) => m.id)));
        return p;
      });
    } catch {
      setFailed(true);
    }
  }, [videoId]);
  useEffect(() => {
    if (!initial) void load();
    fetchBalance().then(setBalance).catch(() => setBalance(null));
  }, [load, initial]);
  useEffect(() => {
    if (page?.state !== "preanalyzing") return;
    // onglet visible seulement : pas de requêtes pour un onglet oublié en arrière-plan
    const id = setInterval(() => { if (document.visibilityState === "visible") void load(); }, POLL_MS);
    return () => clearInterval(id);
  }, [page?.state, load]);

  const count = checked.size + extra.length;
  const total = count * (page?.clip_credits ?? 6);
  const missing = balance && !balance.unlimited ? Math.max(0, total - balance.total) : 0;
  const sorted = useMemo(() => page?.moments ?? [], [page]);

  function toggle(id: number) {
    setChecked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  }
  function addExtra() {
    const a = parseTimecode(startText), b = parseTimecode(endText);
    if (a === null || b === null) { setExtraError(t("errors.bad_time")); return; }
    if (b - a < 10 || b - a > 90) { setExtraError(t("errors.bad_length")); return; }
    setExtra((x) => [...x, { start_s: a, end_s: b }]); setStartText(""); setEndText(""); setExtraError(null);
  }
  async function create() {
    setBusy(true);
    try {
      const res = await chooseMoments(videoId, [...checked], extra);
      toast.success(t("created", { count: res.created }));
      router.push("/app/clips");
    } catch (e) {
      const code = e instanceof AddVideoError ? e.code : "generic";
      toast.error(t.has(`errors.${code}` as "errors.generic") ? t(`errors.${code}` as "errors.generic") : t("errors.generic"));
      setBusy(false);
    }
  }

  if (failed) return <p role="alert" className="text-sm text-danger-ink">{t("errors.generic")}</p>;
  if (!page) return <p className="flex items-center gap-2 text-sm text-ink-muted"><Loader2 aria-hidden="true" className="size-4 animate-spin" />{t("loading")}</p>;
  const header = <PageHeader title={t("title")} description={page.title ?? ""} />;
  if (page.state === "preanalyzing") {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <SearchWait videoId={videoId} fallback={
          <div role="status" className="flex items-start gap-3 rounded-lg border border-border bg-surface p-4">
            <Loader2 aria-hidden="true" className="mt-0.5 size-5 shrink-0 animate-spin text-accent" />
            <div className="flex flex-col gap-1">
              <p className="font-medium text-ink">{t("searching")}</p>
              <p className="text-sm text-ink-muted">{t("searchingHint")}</p>
            </div>
          </div>} />
      </div>
    );
  }
  if (page.state !== "choosing") {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <p className="text-sm text-ink-muted">{t(page.state === "no_clips" ? "none" : page.state === "failed" ? "failed" : "done")}</p>
        <Button asChild variant="outline" className="self-start"><Link href="/app/clips">{t("toClips")}</Link></Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-6 pb-24">
      {header}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-ink-muted">{t("intro", { count: sorted.length })}</p>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => setChecked(new Set(sorted.map((m) => m.id)))}>{t("checkAll")}</Button>
          <Button variant="outline" size="sm" onClick={() => setChecked(new Set())}>{t("uncheckAll")}</Button>
        </div>
      </div>
      <ul className="flex flex-col gap-2">
        {sorted.map((m) => (
          <li key={m.id}>
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-surface p-3 has-[:checked]:border-accent">
              <Checkbox checked={checked.has(m.id)} onCheckedChange={() => toggle(m.id)} className="mt-1" aria-label={m.title} />
              <span className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <span className="font-mono text-sm tabular-nums text-ink-muted">{formatTimecode(m.start_s)}</span>
                  <span className="font-medium break-words text-ink">{m.title}</span>
                  <span className="ml-auto text-sm tabular-nums text-ink-muted">{t("score", { score: m.score.toFixed(1) })}</span>
                </span>
                {m.reason && <span className="text-sm text-ink-muted">{m.reason}</span>}
                {m.sources.length > 0 && (
                  <span className="flex flex-wrap gap-1.5">
                    {m.sources.map((s, i) => (
                      <span key={i} className="rounded-full bg-surface-raised px-2 py-0.5 text-xs text-ink-muted">{s.detail}</span>
                    ))}
                  </span>
                )}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <section aria-labelledby="extra-title" className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4">
        <h2 id="extra-title" className="font-medium text-ink">{t("extraTitle")}</h2>
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="extra-start">{t("start")}</Label>
            <Input id="extra-start" inputMode="numeric" placeholder="01:23:10" className="w-32" value={startText} onChange={(e) => setStartText(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="extra-end">{t("end")}</Label>
            <Input id="extra-end" inputMode="numeric" placeholder="01:24:00" className="w-32" value={endText} onChange={(e) => setEndText(e.target.value)} />
          </div>
          <Button variant="outline" onClick={addExtra}><Plus aria-hidden="true" />{t("add")}</Button>
        </div>
        {extraError && <p role="alert" className="text-sm text-danger-ink">{extraError}</p>}
        {extra.length > 0 && (
          <ul className="flex flex-col gap-1">
            {extra.map((x, i) => (
              <li key={i} className="flex items-center gap-2 text-sm text-ink">
                <span className="font-mono tabular-nums">{formatTimecode(x.start_s)} → {formatTimecode(x.end_s)}</span>
                <Button variant="ghost" size="sm" aria-label={t("remove")} onClick={() => setExtra((e) => e.filter((_, j) => j !== i))}>
                  <Trash2 aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <div className="fixed inset-x-0 bottom-0 z-10 border-t border-border bg-surface/95 px-4 py-3 backdrop-blur md:left-[var(--sidebar-width,0px)]">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3">
          <p data-testid="moments-total" className="text-sm text-ink">
            {t("total", { count, credits: total })}
            {missing > 0 && <span className="ml-2 text-warning-ink">{t("missing", { count: missing })}</span>}
          </p>
          <div className="flex gap-2">
            {missing > 0 && <Button asChild variant="outline"><Link href="/app/subscription">{t("buy")}</Link></Button>}
            <Button disabled={busy || count === 0 || missing > 0} aria-busy={busy || undefined} onClick={() => void create()}>
              {t("create")}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
