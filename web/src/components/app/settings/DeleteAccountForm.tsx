"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BACKEND, navigation } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

/** Suppression définitive du compte, confirmée par le mot de passe (DELETE /me), puis retour à l'accueil. */
export default function DeleteAccountForm({ hasPassword = true }: { hasPassword?: boolean }) {
  const t = useTranslations("settings.account");
  const te = useTranslations("errors");
  const locale = useLocale();
  const hydrated = useHydrated();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!password) return;
    setBusy(true);
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/me`, {
        method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password }),
      });
    } catch {
      setBusy(false);
      return fail(te("unreachable"));
    }
    if (r.status === 204) {
      toast.success(t("done"));
      navigation.go(`/${locale}`);
      return;
    }
    setBusy(false);
    fail(te(r.status === 400 && !hasPassword ? "noPasswordToDelete" : r.status === 400 ? "passwordWrong" : r.status === 409 ? "videosProcessing"
      : r.status === 429 ? "tooManyAttempts" : r.status === 503 ? "unreachable" : "generic"));
  }

  return (
    <form method="post" onSubmit={submit} className="flex max-w-md flex-col gap-4 rounded-lg border border-danger-ink/40 p-4">
      <h3 className="font-medium text-ink">{t("deleteTitle")}</h3>
      <p className="text-sm text-ink-muted">{t("deleteText")}</p>
      {!hasPassword && <p className="text-sm text-ink">{te("noPasswordToDelete")}</p>}
      <div className="flex flex-col gap-2">
        <Label htmlFor="delete-password">{t("password")}</Label>
        <Input id="delete-password" type="password" autoComplete="current-password" value={password}
          disabled={!hasPassword} onChange={(e) => setPassword(e.target.value)} />
      </div>
      <Button type="submit" variant="destructive" disabled={!hydrated || busy || !password} className="w-full sm:w-fit">
        {t("submit")}
      </Button>
      {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
    </form>
  );
}
