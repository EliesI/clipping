"use client";
// Publication d'un clip sur TikTok (spec 2026-10-13), avec les règles d'interface imposées par TikTok : compte qui
// publie, aperçu, légende modifiable, confidentialité sans valeur par défaut parmi celles du compte, interactions
// coupées si le compte les coupe, déclaration du contenu commercial, texte d'accord, maintenant ou programmé.
// Rien n'apparaît si la fonction n'est pas ouverte à ce compte. Suivi des publications du clip sous le bouton.
// Avant l'audit de la publication directe par TikTok : brouillon seulement. TikTok n'accepte pas de légende avec un
// brouillon vidéo : la description (générée si le clip n'en a pas) est copiée, et un QR code ouvre sur le téléphone
// une page pour la copier et la coller dans l'application.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { QrCode, Send } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import CaptionQr from "@/components/app/clips/CaptionQr";
import { Link } from "@/i18n/navigation";
import { apiFetch, BACKEND } from "@/lib/api";
import { activePost, CAPTION_MAX, captionLength, commercialLabel, consentKey, type AccountState, type Creator, emptyForm,
  MIN_DELAY_MS, payload, type Post, type PostForm, PRIVACY_ORDER, problems, suggestCaption, toLocalInput } from "@/lib/tiktok";

const LINK = "rounded-sm font-medium text-accent-ink underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-focus";
const MENTION_KEY = "clipy.caption.mention";   // case « clip fait avec Clipy » de CaptionBox
const MUSIC_URL = "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en";
const BRANDED_URL = "https://www.tiktok.com/legal/page/global/bc-policy/en";

interface Props {
  clipId: number;
  /** Adresse du rendu (aperçu) ; null : clip pas encore rendu. */
  src: string | null;
  ready: boolean;
  durationS: number;
  meta: { title: string | null; description: string; hashtags: string[] } | undefined;
  fallbackCaption: string;
  /** Ouvrir la fenêtre à l'arrivée (lien « Publier sur TikTok » de l'éditeur). */
  autoOpen?: boolean;
}

async function readError(r: Response): Promise<{ code: string; message: string }> {
  try {
    const d = (await r.json()).detail;
    if (d && typeof d === "object") return { code: String(d.code ?? ""), message: String(d.message ?? "") };
    return { code: "", message: typeof d === "string" ? d : "" };
  } catch {
    return { code: "", message: "" };
  }
}

/** Publication immédiate pas encore prise par le serveur : affichée comme un envoi, pas comme une programmation. */
const queued = (p: Post) => p.state === "scheduled" && !p.scheduled;

export default function TikTokPublish({ clipId, src, ready, durationS, meta, fallbackCaption, autoOpen = false }: Props) {
  const t = useTranslations("tiktok");
  const format = useFormatter();
  const [state, setState] = useState<AccountState | null>(null);
  const [posts, setPosts] = useState<Post[]>([]);
  const [open, setOpen] = useState(false);
  const [qr, setQr] = useState<string | null>(null);

  const loadPosts = useCallback(async () => {
    const r = await apiFetch(`${BACKEND}/clips/${clipId}/tiktok`);
    if (r.ok) setPosts((await r.json()).posts as Post[]);
  }, [clipId]);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const r = await apiFetch(`${BACKEND}/tiktok/account`);
        const s = r.ok ? ((await r.json()) as AccountState) : null;
        if (!live || !s) return;
        setState(s);
        if (s.enabled) {
          await loadPosts();
          if (autoOpen) setOpen(true);
        }
      } catch { /* fonction simplement absente */ }
    })();
    return () => { live = false; };
  }, [loadPosts, autoOpen]);

  // suivi : relecture toutes les 5 s tant qu'un envoi est en attente ou en cours chez TikTok
  const busy = posts.some((p) => p.state === "sending" || p.state === "processing" || queued(p));
  useEffect(() => {
    if (!busy) return;
    const id = setInterval(() => { void loadPosts(); }, 5000);
    return () => clearInterval(id);
  }, [busy, loadPosts]);

  if (!state?.enabled) return null;
  const active = activePost(posts);

  async function cancel(id: number) {
    const r = await apiFetch(`${BACKEND}/tiktok/posts/${id}/cancel`, { method: "POST" });
    if (r.ok) toast.success(t("cancelled"));
    else toast.error(t("errors.generic", { message: (await readError(r)).message }));
    await loadPosts();
  }

  return (
    <div className="flex flex-col gap-2">
      <Button type="button" variant="outline" className="self-start" disabled={!ready || !src || !!active}
        onClick={() => setOpen(true)}>
        <Send aria-hidden="true" />{t("publish")}
      </Button>
      {posts.length > 0 && (
        <ul aria-label={t("history")} className="flex flex-col gap-1 text-sm">
          {posts.slice(0, 3).map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className={p.state === "failed" ? "text-danger-ink" : p.state === "published" || p.state === "inbox"
                ? "text-success-ink" : "text-ink-muted"}>
                {t(`states.${queued(p) ? "sending" : p.state}`, { date: format.dateTime(new Date(p.scheduled_at), { dateStyle: "short", timeStyle: "short" }),
                  reason: p.error ?? "—" })}
                {p.mode === "draft" && p.state !== "inbox" ? ` (${t("draftMode")})` : ""}
              </span>
              {p.mode === "draft" && p.caption_token && p.state !== "failed" && p.state !== "cancelled" && (
                <Button type="button" variant="ghost" size="sm" onClick={() => setQr(p.caption_token ?? null)}>
                  <QrCode aria-hidden="true" />{t("captionLink")}
                </Button>
              )}
              {p.state === "scheduled" && !queued(p) && (
                <Button type="button" variant="ghost" size="sm" onClick={() => { void cancel(p.id); }}>{t("cancel")}</Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {open && (
        <PublishDialog clipId={clipId} src={src} durationS={durationS} account={state.account}
          direct={state.direct !== false} needsCaption={!meta?.description}
          caption={suggestCaption(meta, fallbackCaption)} onClose={() => setOpen(false)}
          onDone={() => { void loadPosts(); }} />
      )}
      {qr && (
        <Dialog open onOpenChange={(o) => { if (!o) setQr(null); }}>
          <DialogContent closeLabel={t("close")} className="sm:max-w-sm">
            <DialogHeader>
              <DialogTitle>{t("captionLink")}</DialogTitle>
              <DialogDescription>{t("scanToCopy")}</DialogDescription>
            </DialogHeader>
            <CaptionQr token={qr} label={t("captionLink")} />
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}

function PublishDialog({ clipId, src, durationS, account, direct: directOpen, needsCaption, caption, onClose, onDone }: {
  clipId: number; src: string | null; durationS: number; account: AccountState["account"]; direct: boolean;
  needsCaption: boolean; caption: string; onClose: () => void; onDone: () => void;
}) {
  const t = useTranslations("tiktok");
  const [creator, setCreator] = useState<Creator | null>(null);
  const [blocked, setBlocked] = useState<string | null>(account && account.status === "ok" ? null : t("connectFirst"));
  const [form, setForm] = useState<PostForm>(() => ({ ...emptyForm(caption), mode: directOpen ? "direct" : "draft" }));
  const [sending, setSending] = useState(false);
  const [generating, setGenerating] = useState(needsCaption);
  // brouillon envoyé : jeton de la page « copier la description », et copie réussie sur cet appareil
  const [sent, setSent] = useState<{ token: string | null; copied: boolean } | null>(null);
  // date la plus proche proposée pour une programmation (fixée à l'ouverture)
  const [minAt] = useState(() => toLocalInput(new Date(Date.now() + MIN_DELAY_MS)));
  const set = (patch: Partial<PostForm>) => setForm((f) => ({ ...f, ...patch }));

  useEffect(() => {
    if (blocked) return;
    let live = true;
    (async () => {
      const r = await apiFetch(`${BACKEND}/tiktok/creator`);
      if (!live) return;
      if (r.ok) setCreator((await r.json()) as Creator);
      else {
        const e = await readError(r);
        setBlocked(e.code === "no_account" ? t("connectFirst") : t.has(`errors.${e.code}` as "errors.already")
          ? t(`errors.${e.code}` as "errors.already") : t("errors.generic", { message: e.message }));
      }
    })();
    return () => { live = false; };
  }, [blocked, t]);

  useEffect(() => {
    if (!needsCaption) return;
    let live = true;
    (async () => {
      let clipy = true;
      try { clipy = localStorage.getItem(MENTION_KEY) !== "0"; } catch { /* stockage indisponible */ }
      try {
        const r = await apiFetch(`${BACKEND}/me/clips/${clipId}/description`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clipy }),
        });
        // l'utilisateur n'a pas commencé à écrire : la description générée remplace le titre proposé
        if (live && r.ok) {
          const d = (await r.json()) as { description: string };
          setForm((f) => (f.caption === caption ? { ...f, caption: d.description } : f));
        }
      } catch { /* on garde le titre proposé */ } finally {
        if (live) setGenerating(false);
      }
    })();
    return () => { live = false; };
  }, [needsCaption, clipId, caption]);

  const direct = form.mode === "direct";
  const issues = useMemo(() => (creator ? problems(form, creator, durationS, direct) : []), [form, creator, durationS, direct]);
  const label = commercialLabel(form);
  const options = creator ? PRIVACY_ORDER.filter((p) => creator.privacy_options.includes(p)) : [];

  async function submit() {
    setSending(true);
    // brouillon : copie de la description dès le clic (geste de l'utilisateur, exigé par le presse-papiers)
    const copy = direct ? Promise.resolve(false)
      : navigator.clipboard?.writeText(form.caption).then(() => true, () => false) ?? Promise.resolve(false);
    try {
      const r = await apiFetch(`${BACKEND}/clips/${clipId}/tiktok`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload(form, direct)),
      });
      if (!r.ok) {
        const e = await readError(r);
        toast.error(t.has(`errors.${e.code}` as "errors.already") ? t(`errors.${e.code}` as "errors.already")
          : t("errors.generic", { message: e.message }));
        return;
      }
      const post = (await r.json()) as Post;
      onDone();
      if (direct) {
        toast.success(form.when === "later" ? t("scheduledToast") : t("sent"));
        onClose();
      } else {
        setSent({ token: post.caption_token ?? null, copied: await copy });
      }
    } catch {
      toast.error(t("errors.generic", { message: "" }));
    } finally {
      setSending(false);
    }
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent closeLabel={t("close")} className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        {sent ? (
          <div className="flex flex-col items-center gap-4 text-center text-sm">
            <p className="font-heading text-lg font-bold text-ink">{t("draftSentTitle")}</p>
            <p className="text-ink-muted">{t("draftSentSteps")}</p>
            {sent.copied && <p role="status" className="text-success-ink">{t("draftSentCopied")}</p>}
            {sent.token && (
              <>
                <p className="text-ink-muted">{t("scanToCopy")}</p>
                <CaptionQr token={sent.token} label={t("captionLink")} />
              </>
            )}
          </div>
        ) : blocked ? (
          <div className="flex flex-col items-start gap-3 text-sm">
            <p className="text-ink-muted">{blocked}</p>
            <Button asChild><Link href={{ pathname: "/app/settings", query: { onglet: "accounts" } }}>{t("goSettings")}</Link></Button>
          </div>
        ) : !creator ? (
          <p className="text-sm text-ink-muted" role="status">{t("loading")}</p>
        ) : (
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-[10rem_minmax(0,1fr)]">
            <div className="flex flex-col gap-3">
              <div className="flex min-w-0 items-center gap-2" aria-label={t("account")}>
                {creator.avatar
                  // eslint-disable-next-line @next/next/no-img-element -- avatar en adresse data:, rien à optimiser
                  ? <img src={creator.avatar} alt="" className="size-8 shrink-0 rounded-full border border-border" />
                  : <span aria-hidden="true" className="size-8 shrink-0 rounded-full bg-surface-raised" />}
                <div className="flex min-w-0 flex-col text-sm">
                  <span className="truncate font-medium text-ink">{creator.nickname || creator.display_name}</span>
                  {creator.username && <span className="truncate text-ink-muted">@{creator.username}</span>}
                </div>
              </div>
              {src && (
                <video src={src} controls playsInline muted preload="metadata" aria-label={t("preview")}
                  className="mx-auto aspect-[9/16] w-40 rounded-lg border border-border bg-surface-raised" />
              )}
            </div>
            <div className="flex min-w-0 flex-col gap-4 text-sm">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="tt-caption">{t("caption")}</Label>
                <Textarea id="tt-caption" rows={4} value={form.caption} onChange={(e) => set({ caption: e.target.value })}
                  disabled={generating} placeholder={generating ? t("generating") : undefined}
                  aria-describedby="tt-caption-count" aria-invalid={issues.includes("caption") || undefined} />
                <span id="tt-caption-count" className={issues.includes("caption") ? "text-danger-ink" : "text-ink-faint"}>
                  {generating ? t("generating") : t("captionCount", { count: captionLength(form.caption), max: CAPTION_MAX })}
                </span>
              </div>

              {!directOpen && <p className="rounded-lg border border-border p-3 text-ink-muted">{t("draftOnlyNote")}</p>}
              {directOpen && <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 font-medium text-ink">{t("mode")}</legend>
                <RadioGroup value={form.mode} onValueChange={(v) => set({ mode: v as PostForm["mode"] })}>
                  {(["direct", "draft"] as const).map((m) => (
                    <div key={m} className="flex items-start gap-3">
                      <RadioGroupItem id={`tt-mode-${m}`} value={m} className="mt-0.5" aria-describedby={`tt-mode-${m}-hint`} />
                      <div className="flex flex-col">
                        <Label htmlFor={`tt-mode-${m}`} className="cursor-pointer">{t(m === "direct" ? "modeDirect" : "modeDraft")}</Label>
                        <span id={`tt-mode-${m}-hint`} className="text-ink-muted">{t(m === "direct" ? "modeDirectHint" : "modeDraftHint")}</span>
                      </div>
                    </div>
                  ))}
                </RadioGroup>
              </fieldset>}

              {direct && (
                <>
                  <fieldset className="flex flex-col gap-2">
                    <legend className="mb-1 font-medium text-ink">{t("privacy")}</legend>
                    <RadioGroup value={form.privacy ?? ""} aria-invalid={issues.includes("privacy") || undefined}
                      onValueChange={(v) => set({ privacy: v as PostForm["privacy"] })}>
                      {options.map((p) => {
                        const off = p === "SELF_ONLY" && form.commercial && form.brandContent;
                        return (
                          <div key={p} className="flex items-center gap-3">
                            <RadioGroupItem id={`tt-privacy-${p}`} value={p} disabled={off} />
                            <Label htmlFor={`tt-privacy-${p}`} className={off ? "text-ink-faint" : "cursor-pointer"}>
                              {t(`privacyLevels.${p}`)}{off ? ` — ${t("brandedPrivateHint")}` : ""}
                            </Label>
                          </div>
                        );
                      })}
                    </RadioGroup>
                  </fieldset>

                  <fieldset className="flex flex-col gap-2">
                    <legend className="mb-1 font-medium text-ink">{t("interactions")}</legend>
                    {([["allowComment", "comment", creator.comment_disabled], ["allowDuet", "duet", creator.duet_disabled],
                      ["allowStitch", "stitch", creator.stitch_disabled]] as const).map(([key, name, off]) => (
                      <div key={key} className="flex items-center gap-3">
                        <Checkbox id={`tt-${name}`} checked={!off && form[key]} disabled={off}
                          onCheckedChange={(v) => set({ [key]: v === true } as Partial<PostForm>)} />
                        <Label htmlFor={`tt-${name}`} className={off ? "text-ink-faint" : "cursor-pointer"}>
                          {t(name)}{off ? ` (${t("disabledByAccount")})` : ""}
                        </Label>
                      </div>
                    ))}
                  </fieldset>

                  <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex flex-col">
                        <Label htmlFor="tt-commercial">{t("commercial")}</Label>
                        <span id="tt-commercial-hint" className="text-ink-muted">{t("commercialHint")}</span>
                      </div>
                      <Switch id="tt-commercial" checked={form.commercial} aria-describedby="tt-commercial-hint"
                        onCheckedChange={(v) => set({ commercial: v, brandOrganic: false, brandContent: false })} />
                    </div>
                    {form.commercial && (
                      <div className="flex flex-col gap-2">
                        {([["brandOrganic", "brandOrganicHint"], ["brandContent", "brandContentHint"]] as const).map(([key, hint]) => (
                          <div key={key} className="flex items-start gap-3">
                            <Checkbox id={`tt-${key}`} checked={form[key]} className="mt-0.5" aria-describedby={`tt-${key}-hint`}
                              onCheckedChange={(v) => set({ [key]: v === true, ...(key === "brandContent" && v === true
                                && form.privacy === "SELF_ONLY" ? { privacy: null } : {}) } as Partial<PostForm>)} />
                            <div className="flex flex-col">
                              <Label htmlFor={`tt-${key}`} className="cursor-pointer">{t(key)}</Label>
                              <span id={`tt-${key}-hint`} className="text-ink-muted">{t(hint)}</span>
                            </div>
                          </div>
                        ))}
                        {issues.includes("brandChoice") && <p className="text-warning-ink">{t("brandChoice")}</p>}
                        {label && <p className="text-ink-muted">{t(label)}</p>}
                      </div>
                    )}
                  </div>
                </>
              )}

              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 font-medium text-ink">{t("when")}</legend>
                <RadioGroup value={form.when} className="flex flex-wrap gap-4"
                  onValueChange={(v) => set({ when: v as PostForm["when"], at: form.at || minAt })}>
                  {(["now", "later"] as const).map((w) => (
                    <div key={w} className="flex items-center gap-2">
                      <RadioGroupItem id={`tt-when-${w}`} value={w} />
                      <Label htmlFor={`tt-when-${w}`} className="cursor-pointer">{t(w)}</Label>
                    </div>
                  ))}
                </RadioGroup>
                {form.when === "later" && (
                  <div className="flex flex-col gap-1">
                    <Label htmlFor="tt-at">{t("at")}</Label>
                    <Input id="tt-at" type="datetime-local" value={form.at} min={minAt} className="max-w-64"
                      onChange={(e) => set({ at: e.target.value })} aria-describedby="tt-at-hint"
                      aria-invalid={issues.includes("schedule") || undefined} />
                    <span id="tt-at-hint" className={issues.includes("schedule") ? "text-danger-ink" : "text-ink-faint"}>{t("scheduleHint")}</span>
                  </div>
                )}
              </fieldset>

              {issues.includes("duration") && <p role="alert" className="text-danger-ink">{t("tooLong", { max: creator.max_duration_s })}</p>}
              {issues.includes("caption") && <p className="text-danger-ink">{t("captionTooLong", { max: CAPTION_MAX })}</p>}
              {direct && (
                <p className="text-ink-muted">
                  {t.rich(consentKey(form), {
                    music: (c) => <a href={MUSIC_URL} target="_blank" rel="noreferrer" className={LINK}>{c}</a>,
                    branded: (c) => <a href={BRANDED_URL} target="_blank" rel="noreferrer" className={LINK}>{c}</a>,
                  })}
                </p>
              )}
              <p className="text-ink-faint">{t("processingNote")}</p>
            </div>
          </div>
        )}
        <DialogFooter>
          {sent ? <Button type="button" onClick={onClose}>{t("ok")}</Button>
            : <Button type="button" variant="ghost" onClick={onClose}>{t("close")}</Button>}
          {!sent && !blocked && creator && (
            <Button type="button" disabled={sending || generating || issues.length > 0} onClick={() => { void submit(); }}>
              {form.when === "later" ? t("submitScheduled") : direct ? t("submitDirect") : t("submitDraft")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
