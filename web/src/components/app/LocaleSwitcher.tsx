"use client";
import { useLocale } from "next-intl";
import { useParams, useSearchParams } from "next/navigation";
import { usePathname, useRouter } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { BACKEND } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Bascule FR ↔ EN sur la même page (params et query conservés) ; connecté, enregistre aussi la langue du compte. */
export default function LocaleSwitcher({ label, signedIn }: { label: string; signedIn: boolean }) {
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const { locale: _current, ...params } = useParams();
  const query = Object.fromEntries(useSearchParams().entries());

  function choose(next: (typeof routing.locales)[number]) {
    if (next === locale) return;
    if (signedIn) {
      fetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ locale: next }),
        keepalive: true,
      }).catch(() => undefined);
    }
    // @ts-expect-error -- params correspond toujours au pathname de la page courante
    router.replace({ pathname, params, query }, { locale: next });
  }

  return (
    <div role="group" aria-label={label} className="inline-flex rounded-full border border-border-strong p-0.5">
      {routing.locales.map((l) => (
        <button key={l} type="button" lang={l} aria-pressed={l === locale} onClick={() => choose(l)}
          className={cn("min-h-10 min-w-10 rounded-full px-2 text-xs font-semibold transition-colors outline-none md:min-h-8 md:min-w-8",
            "focus-visible:ring-2 focus-visible:ring-focus",
            l === locale ? "bg-accent-soft text-accent-ink" : "text-ink-muted hover:text-ink")}>
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
