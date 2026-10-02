"use client";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";

// Frontière d'erreur des pages (API injoignable ou en erreur : ServiceUnavailable de lib/session.ts).
export default function ErrorPage({ reset }: { reset: () => void }) {
  const t = useTranslations();
  return (
    <div role="alert" className="mx-auto flex min-h-[60vh] max-w-md flex-col items-center justify-center gap-4 px-4 text-center">
      <h1 className="font-heading text-xl font-bold text-ink">{t("errors.unavailableTitle")}</h1>
      <p className="text-ink-muted">{t("errors.unavailableText")}</p>
      <Button type="button" variant="secondary" onClick={reset}>{t("common.retry")}</Button>
    </div>
  );
}
