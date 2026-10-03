"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { navigation } from "@/lib/api";
import { BillingError, isPlan, startCheckout } from "@/lib/billing";

/** Visiteur : inscription puis Facturation avec la formule choisie. Connecté : Stripe Checkout (déjà abonné :
 *  Facturation, d'où l'on change de formule par le portail). */
export default function SubscribeButton({ plan, signedIn, featured }: { plan: string; signedIn: boolean; featured: boolean }) {
  const t = useTranslations("landing.pricing");
  const tb = useTranslations("billing.errors");
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const variant = featured ? "primary" : "outline";
  const billingPath = `/${locale}/app/settings?onglet=billing`;
  if (!signedIn || !isPlan(plan)) {
    const suite = isPlan(plan) ? `${billingPath}&formule=${plan}` : billingPath;
    return (
      <Button asChild variant={variant} className="mt-8 w-full">
        <Link href={{ pathname: "/inscription", query: { suite } }}>{t("subscribe")}</Link>
      </Button>
    );
  }
  async function subscribe() {
    if (!isPlan(plan)) return;
    setBusy(true);
    setError(null);
    try {
      navigation.go(await startCheckout({ plan }));
    } catch (e) {
      if (e instanceof BillingError && e.code === "already_subscribed") {
        navigation.go(billingPath);
        return;
      }
      const code = e instanceof BillingError ? e.code : "generic";
      setError(code === "billing_unavailable" || code === "email_unverified" ? tb(code) : tb("generic"));
      setBusy(false);
    }
  }
  return (
    <div className="mt-8 flex flex-col gap-2">
      <Button variant={variant} className="w-full" onClick={subscribe} disabled={busy} aria-busy={busy || undefined}>
        {t("subscribe")}
      </Button>
      {error && <p role="alert" className="text-sm text-danger-ink">{error}</p>}
    </div>
  );
}
