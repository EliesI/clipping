"use client";
// Comptes connectés (spec TikTok 2026-10-13) : compte TikTok relié (avatar, nom, état), connexion par navigation complète
// vers TikTok (retour ici avec `?tiktok=ok|annule|autorisations|erreur`), déconnexion.
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useRouter } from "@/i18n/navigation";
import { apiFetch, BACKEND } from "@/lib/api";
import type { TikTokAccount } from "@/lib/tiktok";

const RESULTS = ["ok", "annule", "autorisations", "erreur"] as const;

export default function ConnectedAccounts({ initial, result }: { initial: TikTokAccount | null; result: string | null }) {
  const t = useTranslations("settings.accounts");
  const te = useTranslations("errors");
  const router = useRouter();
  const [account, setAccount] = useState(initial);
  const [busy, setBusy] = useState(false);
  const shown = useRef(false);

  // issue de l'aller-retour chez TikTok : un message, puis l'adresse nettoyée (un rechargement ne le remontre pas)
  useEffect(() => {
    if (shown.current || !result) return;
    shown.current = true;
    const known = RESULTS.find((r) => r === result);
    if (known === "ok") toast.success(t("result.ok"));
    else if (known) toast.error(t(`result.${known}`));
    router.replace({ pathname: "/app/settings", query: { onglet: "accounts" } }, { scroll: false });
  }, [result, router, t]);

  async function disconnect() {
    setBusy(true);
    try {
      const r = await apiFetch(`${BACKEND}/tiktok/account`, { method: "DELETE" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setAccount(null);
      toast.success(t("disconnected"));
    } catch {
      toast.error(te("generic"));
    } finally {
      setBusy(false);
    }
  }

  const connect = (
    // navigation complète : TikTok renvoie ensuite vers /backend/tiktok/callback
    <Button asChild variant={account ? "outline" : "primary"}>
      <a href={`${BACKEND}/tiktok/start`}>{account ? t("reconnect") : t("connect")}</a>
    </Button>
  );
  return (
    <section aria-labelledby="tiktok-account" className="flex max-w-xl flex-col gap-3 rounded-lg border border-border p-4">
      <h3 id="tiktok-account" className="font-heading text-base font-semibold text-ink">{t("tiktok")}</h3>
      {account ? (
        <>
          <div className="flex min-w-0 items-center gap-3">
            {account.avatar
              // eslint-disable-next-line @next/next/no-img-element -- avatar en adresse data:, rien à optimiser
              ? <img src={account.avatar} alt="" className="size-10 shrink-0 rounded-full border border-border" />
              : <span aria-hidden="true" className="size-10 shrink-0 rounded-full bg-surface-raised" />}
            <div className="flex min-w-0 flex-col">
              <span className="truncate font-medium text-ink">{account.display_name || "TikTok"}</span>
              <span className={account.status === "ok" ? "text-sm text-success-ink" : "text-sm text-warning-ink"}>
                {account.status === "ok" ? t("connected") : t("needsReconnect")}
              </span>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {account.status !== "ok" && connect}
            <Button type="button" variant="outline" disabled={busy} onClick={disconnect}>{t("disconnect")}</Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-ink-muted">{t("none")}</p>
          <div>{connect}</div>
        </>
      )}
    </section>
  );
}
