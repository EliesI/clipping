import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import CopyCaption from "@/components/app/clips/CopyCaption";
import type { Locale } from "@/i18n/routing";

// Description d'un brouillon TikTok à copier sur le téléphone (lien du QR code de la fenêtre d'envoi), sans connexion.
const API = process.env.API_URL ?? "http://localhost:8000";

type Props = { params: Promise<{ locale: string; token: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "captionPage" });
  return { title: t("title"), description: t("description"), robots: { index: false, follow: false } };
}

async function readCaption(token: string): Promise<string | null> {
  try {
    const r = await fetch(`${API}/tiktok/caption/${encodeURIComponent(token)}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as { caption: string }).caption : null;
  } catch {
    return null;
  }
}

export default async function CaptionPage({ params }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale as Locale);
  const [t, caption] = await Promise.all([getTranslations("captionPage"), readCaption(token)]);
  return (
    <div className="mx-auto flex max-w-md flex-col gap-4">
      <h1 className="font-heading text-2xl font-bold text-ink">{t("title")}</h1>
      {caption === null ? <p className="text-ink-muted">{t("expired")}</p> : (
        <>
          <p className="text-ink-muted">{t("intro")}</p>
          <CopyCaption caption={caption} label={t("copy")} done={t("copied")} />
        </>
      )}
    </div>
  );
}
