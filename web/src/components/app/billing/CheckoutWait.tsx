"use client";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { CheckCircle2, Clock, Loader2, SearchX } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { BillingError, checkoutDone } from "@/lib/billing";

const POLL_MS = 2000;
const SLOW_MS = 30_000;

/** Après Stripe Checkout : les crédits ne sont jamais accordés au retour, on attend le webhook (GET
 *  /billing/checkout-status toutes les 2 s) ; au bout de 30 s, le délai est affiché et l'attente continue. */
export default function CheckoutWait({ sessionId }: { sessionId: string | null }) {
  const t = useTranslations("billing.success");
  const [state, setState] = useState<"waiting" | "slow" | "done" | "missing">(sessionId ? "waiting" : "missing");
  useEffect(() => {
    if (!sessionId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    async function tick() {
      try {
        if (await checkoutDone(sessionId as string)) {
          if (!stopped) setState("done");
          return;
        }
      } catch (e) {
        // juste après le retour de Stripe, la session peut ne pas encore être lisible : on réessaie 30 s
        if (e instanceof BillingError && e.code === "unknown_session" && Date.now() - started >= SLOW_MS) {
          if (!stopped) setState("missing");
          return;
        }
      }
      if (stopped) return;
      if (Date.now() - started >= SLOW_MS) setState("slow");
      timer = setTimeout(tick, POLL_MS);
    }
    void tick();
    return () => { stopped = true; clearTimeout(timer); };
  }, [sessionId]);
  const Icon = { waiting: Loader2, slow: Clock, done: CheckCircle2, missing: SearchX }[state];
  return (
    <div role="status" aria-live="polite" className="flex flex-col items-start gap-4 rounded-lg border border-border bg-surface p-6">
      <p className="flex items-start gap-3 text-ink">
        <Icon aria-hidden="true" className={state === "waiting" ? "mt-0.5 size-5 shrink-0 animate-spin text-accent-ink"
          : state === "done" ? "mt-0.5 size-5 shrink-0 text-success-ink" : "mt-0.5 size-5 shrink-0 text-ink-muted"} />
        <span>{t(state)}</span>
      </p>
      {state !== "waiting" && (
        <Button asChild variant={state === "done" ? "primary" : "outline"}>
          <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }}>{t("back")}</Link>
        </Button>
      )}
    </div>
  );
}
