"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Link } from "@/i18n/navigation";
import { BACKEND, navigation } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

const INLINE_LINK = "rounded-sm font-medium text-accent-ink underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-focus";

/** Case « J'accepte les CGU/CGV… » (même texte et liens qu'à l'inscription) puis POST /auth/terms et la suite. */
export default function TermsForm({ suite }: { suite: string }) {
  const t = useTranslations("auth");
  const te = useTranslations("errors");
  const locale = useLocale();
  const hydrated = useHydrated();
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!checked) return fail(te("termsRequired"));
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`${BACKEND}/auth/terms`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ accept_terms: true }),
      });
      if (r.status === 204) return navigation.go(suite);
      fail(te("generic"));
    } catch {
      fail(te("unreachable"));
    }
    setBusy(false);
  }

  async function logout() {
    await fetch(`${BACKEND}/auth/logout`, { method: "POST" }).catch(() => undefined);
    navigation.go(`/${locale}`);
  }

  const termsError = error && !checked ? error : null;
  return (
    <form method="post" onSubmit={submit} noValidate className="flex flex-col gap-6">
      <Field orientation="horizontal" className="items-start" data-invalid={termsError ? true : undefined}>
        <Checkbox id="terms-accept" checked={checked} onCheckedChange={(v) => setChecked(v === true)}
          className="mt-0.5 max-md:after:-inset-3.5" aria-invalid={termsError ? true : undefined}
          aria-describedby={termsError ? "terms-accept-error" : undefined} />
        <div className="flex flex-col gap-1">
          <FieldLabel htmlFor="terms-accept" className="block w-full text-sm font-normal leading-snug">
            {t.rich("terms", {
              terms: (c) => <Link href="/cgv" target="_blank" className={INLINE_LINK}>{c}</Link>,
              privacy: (c) => <Link href="/confidentialite" target="_blank" className={INLINE_LINK}>{c}</Link>,
            })}
          </FieldLabel>
          {termsError && <FieldError id="terms-accept-error" role={undefined}>{termsError}</FieldError>}
        </div>
      </Field>
      <Button type="submit" size="lg" disabled={!hydrated || busy} className="w-full">{t("acceptTerms.submit")}</Button>
      {error && checked && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
      <Button type="button" variant="ghost" onClick={() => { void logout(); }} className="w-full">
        {t("acceptTerms.logout")}
      </Button>
    </form>
  );
}
