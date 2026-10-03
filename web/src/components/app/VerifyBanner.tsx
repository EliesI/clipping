"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { apiFetch, BACKEND } from "@/lib/api";

/** Bandeau du backoffice tant que l'adresse n'est pas confirmée : paiement et ajout de vidéo refusés (403). */
export default function VerifyBanner({ email }: { email: string }) {
  const t = useTranslations("auth.verifyBanner");
  const te = useTranslations("errors");
  const [busy, setBusy] = useState(false);

  async function resend() {
    setBusy(true);
    try {
      const r = await apiFetch(`${BACKEND}/auth/verify/resend`, { method: "POST" });
      if (r.status === 204) toast.success(t("sent"));
      else if (r.status === 409) location.reload();          // déjà confirmée (dans un autre onglet)
      else toast.error(te(r.status === 429 ? "tooManyAttempts" : "generic"));
    } catch {
      toast.error(te("unreachable"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div role="status"
      className="flex flex-col gap-3 border-b border-border bg-warning px-4 py-3 text-sm text-warning-ink sm:flex-row sm:items-center sm:justify-between md:px-6">
      <p className="min-w-0 break-words">{t("text", { email })}</p>
      <Button size="sm" variant="secondary" onClick={resend} disabled={busy} className="w-full shrink-0 sm:w-auto">
        {t("resend")}
      </Button>
    </div>
  );
}
