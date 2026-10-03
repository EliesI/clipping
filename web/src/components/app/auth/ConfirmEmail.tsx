"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";

const LINK = "inline-flex min-h-10 items-center justify-center rounded-full bg-accent px-5 text-sm font-medium text-white outline-none hover:bg-accent-hover focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2";

/** Confirme l'adresse au chargement (POST, une seule fois : les aperçus de liens des messageries font des GET). */
export default function ConfirmEmail({ token }: { token: string }) {
  const t = useTranslations("auth.confirm");
  const te = useTranslations("errors");
  const [state, setState] = useState<"checking" | "done" | "error">("checking");
  const [message, setMessage] = useState("");
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    (async () => {
      try {
        const r = await fetch(`${BACKEND}/auth/verify`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
        });
        if (r.ok) return setState("done");
        let code: unknown = null;
        try { code = (await r.json())?.detail?.code; } catch { /* corps illisible */ }
        setMessage(te(code === "expired_token" ? "expiredToken" : code === "invalid_token" ? "invalidToken"
          : r.status === 429 ? "tooManyAttempts" : "generic"));
      } catch {
        setMessage(te("unreachable"));
      }
      setState("error");
    })();
  }, [token, te]);

  return (
    <div data-state={state} className="flex flex-col gap-4">
      {state === "checking" && <p role="status" className="text-center text-sm text-ink-muted">{t("checking")}</p>}
      {state === "done" && <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("done")}</p>}
      {state === "error" && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{message}</p>}
      {state !== "checking" && <Link href="/app" className={LINK}>{t("toApp")}</Link>}
    </div>
  );
}
