"use client";
// QR code vers la page publique « copier la description » d'un brouillon TikTok (TikTok n'accepte pas de légende avec
// une vidéo envoyée en brouillon : on la colle à la main dans l'application, sur le téléphone).
import { useEffect, useState } from "react";
import { useLocale } from "next-intl";
import QRCode from "qrcode";
import { getPathname } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

export function captionUrl(origin: string, locale: Locale, token: string): string {
  return origin + getPathname({ locale, href: { pathname: "/legende/[token]", params: { token } } });
}

export default function CaptionQr({ token, label }: { token: string; label: string }) {
  const locale = useLocale() as Locale;
  const [src, setSrc] = useState<string | null>(null);
  const url = typeof window === "undefined" ? "" : captionUrl(window.location.origin, locale, token);

  useEffect(() => {
    if (!url) return;
    let live = true;
    QRCode.toDataURL(url, { margin: 1, width: 176 })   // noir sur blanc : lisible par tous les téléphones
      .then((d) => { if (live) setSrc(d); }).catch(() => undefined);
    return () => { live = false; };
  }, [url]);

  return (
    <figure className="flex flex-col items-center gap-2">
      {src
        // eslint-disable-next-line @next/next/no-img-element -- QR code en adresse data:, rien à optimiser
        ? <img src={src} alt={label} width={176} height={176} className="rounded-md border border-border" />
        : <span aria-hidden="true" className="size-44 rounded-md bg-surface-raised" />}
      <figcaption className="max-w-60 break-all text-center text-xs text-ink-faint">{url}</figcaption>
    </figure>
  );
}
