"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { apiFetch, BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

/** E-mails facultatifs : « clips prêts » (enregistré dès le changement). */
export default function NotificationsForm({ initial }: { initial: boolean }) {
  const t = useTranslations("settings.notifications");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [on, setOn] = useState(initial);
  const [busy, setBusy] = useState(false);

  async function change(value: boolean) {
    setBusy(true);
    setOn(value);
    try {
      const r = await apiFetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notify_clips_ready: value }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      toast.success(t("saved"));
    } catch {
      setOn(!value);
      toast.error(te("generic"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex max-w-md items-start justify-between gap-4">
      <div className="flex min-w-0 flex-col gap-1">
        <Label htmlFor="notify-clips">{t("clipsReady")}</Label>
        <p id="notify-clips-hint" className="text-sm text-ink-muted">{t("clipsReadyHint")}</p>
      </div>
      <Switch id="notify-clips" checked={on} disabled={!hydrated || busy} onCheckedChange={change}
        aria-describedby="notify-clips-hint" />
    </div>
  );
}
