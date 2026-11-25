"use client";
import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Link, useRouter } from "@/i18n/navigation";
import { type Balance, fetchBalance, hoursLabel } from "@/lib/billing";
import { formatTimecode, minutesFor, parseTimecode } from "@/lib/timecode";
import {
  AddVideoError, addVideo, CLIP_CREDITS, fetchProfiles, fetchQuote, KINDS, MAX_CLIP_S, MIN_RANGE_S, probeUrl, type Quote,
  uploadFile, type VideoKind,
} from "@/lib/videos";

type Source =
  | { kind: "url"; url: string; title: string; duration: number; profile: string; maxClip: number; videoKind?: VideoKind }
  | { kind: "upload"; uploadId: string; title: string; duration: number; profile: string; maxClip: number; videoKind?: VideoKind };
type Step = "source" | "preview" | "confirm";
type Range = { start: number; end: number; choose: boolean } | { error: "bad_time" | "bad_range" };

const FIELD = "min-h-10 w-full rounded-md border border-border-strong bg-canvas px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus";

/** Ajout d'une vidéo en trois étapes : source (lien ou fichier, barre de progression de l'envoi), aperçu (titre,
 *  durée, plage hh:mm:ss, profil et type de vidéo devinés), confirmation (coût, solde après ; bouton désactivé si le
 *  solde manque). Plage plus longue qu'un clip : recherche des moments, débitée en temps d'analyse (minutes
 *  commencées de la plage), puis écran de choix (1 clip par moment) ; sinon un clip. */
export default function AddVideoDialog({ open, onOpenChange, initialUrl = "" }: {
  open: boolean; onOpenChange: (open: boolean) => void;
  /** Lien pré-rempli (arrivée depuis la barre « Colle ton lien » de l'accueil). */
  initialUrl?: string;
}) {
  const t = useTranslations("addVideo");
  const router = useRouter();
  const [step, setStep] = useState<Step>("source");
  const [mode, setMode] = useState<"url" | "file">("url");
  const [url, setUrl] = useState(initialUrl);
  const [source, setSource] = useState<Source | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [startText, setStartText] = useState("00:00:00");
  const [endText, setEndText] = useState("");
  const [profile, setProfile] = useState("default");
  const [profiles, setProfiles] = useState<string[]>(["default"]);
  const [videoKind, setVideoKind] = useState<VideoKind | "auto">("auto");
  const tk = useTranslations("scoring");
  const [balance, setBalance] = useState<Balance | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  // rediff Twitch réservée aux abonnés : on bascule sur l'envoi du fichier, avec la marche à suivre
  const [subOnly, setSubOnly] = useState(false);

  useEffect(() => {
    if (!open) return;
    fetchProfiles().then(setProfiles).catch(() => setProfiles(["default"]));
    fetchBalance().then(setBalance).catch(() => setBalance(null));   // inconnu : l'API tranchera (402)
  }, [open]);

  const message = (e: unknown) => {
    const code = e instanceof AddVideoError ? e.code : "generic";
    // solde insuffisant (402) : ce qui manque, dans son unité
    if (e instanceof AddVideoError && code === "insufficient_credits" && e.needed > e.available) {
      const gap = e.needed - e.available;
      return e.unit === "minutes" ? t("insufficientMinutes", { hours: hoursLabel(gap) }) : t("insufficientClips", { count: gap });
    }
    return t.has(`errors.${code}` as "errors.generic") ? t(`errors.${code}` as "errors.generic") : t("errors.generic");
  };
  const label = (p: string) => (t.has(`profiles.${p}` as "profiles.default") ? t(`profiles.${p}` as "profiles.default") : p);

  function reset() {
    setStep("source"); setSource(null); setUrl(""); setProgress(null); setError(null); setBusy(false); setSubOnly(false);
    setStartText("00:00:00"); setEndText("");
  }
  function change(next: boolean) {
    if (!next && busy) return;            // pas de fermeture pendant un envoi
    if (!next) reset();
    onOpenChange(next);
  }
  function ready(s: Source) {
    setSource(s); setProfile(s.profile); setVideoKind(s.videoKind ?? "auto");
    setStartText("00:00:00"); setEndText(formatTimecode(s.duration));
    setError(null); setStep("preview");
  }

  async function checkUrl() {
    setBusy(true); setError(null);
    try {
      const p = await probeUrl(url.trim());
      ready({ kind: "url", url: p.url, title: p.title ?? p.url, duration: p.duration_s, profile: p.profile,
        maxClip: p.max_clip_s ?? MAX_CLIP_S, videoKind: p.kind });
    } catch (e) {
      setError(message(e));
      if (e instanceof AddVideoError && e.code === "sub_only") { setSubOnly(true); setMode("file"); }
      if (e instanceof AddVideoError && e.code === "youtube_unavailable") setMode("file");
    } finally {
      setBusy(false);
    }
  }

  async function sendFile(file: File) {
    setBusy(true); setError(null); setProgress(0);
    try {
      const up = await uploadFile(file, setProgress);
      ready({ kind: "upload", uploadId: up.upload_id, title: up.filename, duration: up.duration_s, profile: "default",
        maxClip: MAX_CLIP_S });
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false); setProgress(null);
    }
  }

  const range = useMemo<Range | null>(() => {
    if (!source) return null;
    const start = parseTimecode(startText), endValue = parseTimecode(endText);
    if (start === null || endValue === null) return { error: "bad_time" };
    // fin affichée à la seconde inférieure : la laisser telle quelle garde la vidéo jusqu'au bout
    const end = endValue >= Math.floor(source.duration) ? source.duration : endValue;
    if (start >= end || end - start < MIN_RANGE_S) return { error: "bad_range" };
    return { start, end, choose: end - start > source.maxClip };
  }, [source, startText, endText]);
  const valid = range !== null && !("error" in range) ? range : null;
  // sans assez d'heures de rediff, une vidéo de 10 min au plus est montée directement (devis de l'API) : coût en clips
  const direct = !!(valid?.choose && quote?.direct);
  const choose = !!valid?.choose && !direct;
  // coût : temps d'analyse de la recherche des moments (devis de l'API, en minutes) ou des clips
  const unit = choose ? "minutes" : "clips";
  // (avant le devis : minutes commencées de la plage, même calcul que l'API)
  const cost = !valid ? 0 : choose ? (quote?.minutes ?? minutesFor(valid.end - valid.start))
    : direct ? (quote?.direct_clips ?? CLIP_CREDITS) : CLIP_CREDITS;
  // disponible : minutes du devis (plus fraîches), sinon le solde lu à l'ouverture ; null : sans limite ou inconnu
  const available = !valid || !balance || balance.unlimited ? null
    : unit === "minutes" ? (quote?.left_minutes ?? balance.minutes.total) : balance.clips.total;
  const missing = available === null ? 0 : Math.max(0, cost - available);
  const fmt = (n: number) => (unit === "minutes" ? hoursLabel(n) : t("clipsValue", { count: n }));

  async function toConfirm() {
    if (!valid) return;
    setError(null); setQuote(null); setStep("confirm");
    if (valid.choose) fetchQuote(valid.end - valid.start).then(setQuote).catch(() => setQuote(null));
  }

  async function confirm() {
    if (!source || !valid) return;
    setBusy(true); setError(null);
    try {
      const res = await addVideo({
        ...(source.kind === "url" ? { url: source.url } : { upload_id: source.uploadId }), profile, kind: videoKind,
        ...(valid.start > 0 ? { start_s: valid.start } : {}), ...(valid.end < source.duration ? { end_s: valid.end } : {}),
      });
      toast.success(res.existing ? t("existing") : res.mode === "choose" ? t("searching") : t("added"));
      reset();
      onOpenChange(false);
      if (res.mode === "choose") router.push({ pathname: "/app/videos/[id]/moments", params: { id: res.id } });
      else router.refresh();              // listes et solde de la barre latérale à jour
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }

  const steps: Step[] = ["source", "preview", "confirm"];
  const alert = error ?? (step === "preview" && range && "error" in range ? t(`errors.${range.error}`) : null);
  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent closeLabel={t("close")} className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("stepOf", { n: steps.indexOf(step) + 1, name: t(`steps.${step}`) })}</DialogDescription>
        </DialogHeader>

        {step === "source" && (
          <Tabs value={mode} onValueChange={(v) => { setMode(v as "url" | "file"); if (!subOnly) setError(null); }}>
            <TabsList className="w-full">
              <TabsTrigger value="url" className="flex-1" disabled={busy}>{t("link")}</TabsTrigger>
              <TabsTrigger value="file" className="flex-1" disabled={busy}>{t("file")}</TabsTrigger>
            </TabsList>
            <TabsContent value="url" className="mt-4 flex flex-col gap-2">
              <Label htmlFor="add-url">{t("urlLabel")}</Label>
              <Input id="add-url" type="url" inputMode="url" autoComplete="off" placeholder="https://…" value={url}
                onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && url.trim()) void checkUrl(); }} />
              <p className="text-xs text-ink-muted">{busy ? t("checking") : t("urlHint")}</p>
            </TabsContent>
            <TabsContent value="file" className="mt-4 flex flex-col gap-2">
              <Label htmlFor="add-file">{t("fileLabel")}</Label>
              <Input id="add-file" type="file" accept=".mp4,.mov,.mkv,.webm,video/mp4,video/quicktime,video/x-matroska,video/webm"
                disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; if (f) void sendFile(f); }} />
              <p className="text-xs text-ink-muted">{t("fileHint")}</p>
              {subOnly && <p className="rounded-md bg-info px-3 py-2 text-sm text-info-ink">{t("subOnlyHint")}</p>}
              {progress !== null && (
                <div className="flex flex-col gap-1">
                  <div role="progressbar" aria-label={t("uploadingLabel")} aria-valuemin={0} aria-valuemax={100}
                    aria-valuenow={Math.round(progress * 100)} className="h-2 overflow-hidden rounded-full bg-surface-raised">
                    <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${Math.round(progress * 100)}%` }} />
                  </div>
                  <p className="text-xs text-ink-muted tabular-nums">{t("uploading", { pct: Math.round(progress * 100) })}</p>
                </div>
              )}
            </TabsContent>
          </Tabs>
        )}

        {step === "preview" && source && (
          <div className="flex flex-col gap-4">
            <div className="min-w-0">
              <p className="font-medium break-words text-ink">{source.title}</p>
              <p className="text-sm text-ink-muted">{t("duration", { duration: formatTimecode(source.duration) })}</p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="add-start">{t("start")}</Label>
                <Input id="add-start" inputMode="numeric" value={startText} onChange={(e) => setStartText(e.target.value)} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="add-end">{t("end")}</Label>
                <Input id="add-end" inputMode="numeric" value={endText} onChange={(e) => setEndText(e.target.value)} />
              </div>
            </div>
            <p className="text-xs text-ink-muted">{t("rangeHint")}</p>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="add-profile">{t("profile")}</Label>
              <select id="add-profile" className={FIELD} value={profile} onChange={(e) => setProfile(e.target.value)}>
                {[...new Set([...profiles, profile])].map((p) => <option key={p} value={p}>{label(p)}</option>)}
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="add-kind">{t("kind")}</Label>
              <select id="add-kind" className={FIELD} value={videoKind} aria-describedby="add-kind-hint"
                onChange={(e) => setVideoKind(e.target.value as VideoKind | "auto")}>
                {videoKind === "auto" && <option value="auto">{t("kindAuto")}</option>}
                {KINDS.map((k) => <option key={k} value={k}>{tk(`kinds.${k}`)}</option>)}
              </select>
              <p id="add-kind-hint" className="text-xs text-ink-muted">{t("kindHint")}</p>
            </div>
          </div>
        )}

        {step === "confirm" && valid && (
          <div className="flex flex-col gap-3">
            <dl className="grid grid-cols-2 gap-3">
              <div className="rounded-lg border border-border bg-canvas p-3">
                <dt className="text-xs text-ink-muted">{choose ? t("searchCost") : direct ? t("directCost") : t("cost")}</dt>
                <dd data-testid="cost" className="font-heading text-lg font-semibold tabular-nums text-ink">
                  {fmt(cost)}
                </dd>
              </div>
              {available !== null && (
                <div className="rounded-lg border border-border bg-canvas p-3">
                  <dt className="text-xs text-ink-muted">{t("balanceAfter")}</dt>
                  <dd data-testid="balance-after" className="font-heading text-lg font-semibold tabular-nums text-ink">
                    {fmt(Math.max(0, available - cost))}
                  </dd>
                </div>
              )}
            </dl>
            {choose && (
              <p className="text-sm text-ink-muted">{t("searchHint", { count: quote?.clip_credits ?? CLIP_CREDITS })}</p>
            )}
            {direct && <p data-testid="direct-hint" className="text-sm text-info-ink">{t("directHint", { count: cost })}</p>}
            {balance?.unlimited && <p className="text-sm text-info-ink">{t("unlimited")}</p>}
            {missing > 0 && (
              <div className="flex flex-col gap-2">
                <p className="text-sm text-warning-ink">
                  {unit === "minutes" ? t("insufficientMinutes", { hours: hoursLabel(missing) }) : t("insufficientClips", { count: missing })}
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button asChild variant="outline" size="sm">
                    <Link href={{ pathname: "/app/subscription", hash: "packs" }}>{t(unit === "minutes" ? "buyHours" : "buyClips")}</Link>
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <Link href={{ pathname: "/app/subscription", hash: "plans" }}>{t("seePlans")}</Link>
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}

        {alert && <p role="alert" className="text-sm text-danger-ink">{alert}</p>}

        <DialogFooter className="flex-col-reverse gap-2 sm:flex-row">
          {step !== "source" && (
            <Button variant="outline" disabled={busy} onClick={() => { setError(null); setStep(step === "confirm" ? "preview" : "source"); }}>
              {t("back")}
            </Button>
          )}
          {step === "source" && mode === "url" && (
            <Button disabled={busy || !url.trim()} aria-busy={busy || undefined} onClick={() => void checkUrl()}>{t("continue")}</Button>
          )}
          {step === "preview" && (
            <Button disabled={!valid} onClick={() => void toConfirm()}>{t("continue")}</Button>
          )}
          {step === "confirm" && (
            <Button disabled={busy || missing > 0 || (valid?.choose && !quote)} aria-busy={busy || undefined}
              onClick={() => void confirm()}>{choose ? t("findMoments") : t("confirm")}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
