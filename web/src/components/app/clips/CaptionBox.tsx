"use client";
// Description TikTok du clip écrite par Claude à partir de ses paroles (30 par jour et par compte) : accroche, crédit
// du stream, mention Clipy facultative et hashtags ; alerte à part si l'audio risque d'être sanctionné par TikTok.
import { useState } from "react";
import { useTranslations } from "next-intl";
import { AlertTriangle, Sparkles } from "lucide-react";
import CopyButton from "@/components/app/CopyButton";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { apiFetch, BACKEND } from "@/lib/api";

const CLIPY_KEY = "clipy.caption.mention";

interface Props {
  clipId: number;
  description: string | null;
  left: number;
  onGenerated: (meta: { description: string; hashtags: string[] }) => void;
}

export default function CaptionBox({ clipId, description, left: initialLeft, onGenerated }: Props) {
  const t = useTranslations("clip.caption");
  const tc = useTranslations("clip");
  const [text, setText] = useState(description);
  const [warning, setWarning] = useState<string | null>(null);
  const [left, setLeft] = useState(initialLeft);
  const [clipy, setClipy] = useState(() => {
    try { return localStorage.getItem(CLIPY_KEY) !== "0"; } catch { return true; }    // stockage indisponible
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggleClipy(v: boolean) {
    setClipy(v);
    try { localStorage.setItem(CLIPY_KEY, v ? "1" : "0"); } catch { /* stockage indisponible */ }
  }

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      const r = await apiFetch(`${BACKEND}/me/clips/${clipId}/description`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clipy }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (d?.detail?.code === "caption_limit") setLeft(0);
        setError(d?.detail?.code === "caption_limit" ? t("limit") : t("failed"));
        return;
      }
      setText(d.description);
      setWarning(d.warning);
      setLeft(d.captions_left);
      onGenerated({ description: d.description, hashtags: d.hashtags });
    } catch {
      setError(t("failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="clip-caption" className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="clip-caption" className="font-heading text-base font-semibold text-ink">{t("title")}</h3>
        <span className="text-xs text-ink-faint">{t("left", { left })}</span>
      </div>
      {text ? (
        <p className="whitespace-pre-wrap break-words rounded-md bg-surface-raised p-3 text-ink">{text}</p>
      ) : (
        <p className="text-ink-muted">{t("empty")}</p>
      )}
      {warning && (
        <p role="alert" className="flex items-start gap-1.5 text-warning-ink">
          <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0" /><span>{warning}</span>
        </p>
      )}
      {error && <p role="alert" className="text-danger-ink">{error}</p>}
      <div className="flex items-center gap-2">
        <Checkbox id="caption-clipy" checked={clipy} onCheckedChange={(v) => toggleClipy(v === true)} />
        <Label htmlFor="caption-clipy" className="cursor-pointer font-normal">{t("mention")}</Label>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => { void generate(); }} disabled={busy || left <= 0}>
          <Sparkles aria-hidden="true" />{busy ? t("busy") : text ? t("regenerate") : t("generate")}
        </Button>
        {text && <CopyButton text={text} labels={{ copy: tc("copy"), copied: tc("copied"), failed: tc("copyFailed") }} />}
      </div>
    </section>
  );
}
