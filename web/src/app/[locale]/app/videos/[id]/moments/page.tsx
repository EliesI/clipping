import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import MomentPicker from "@/components/app/moments/MomentPicker";
import type { Locale } from "@/i18n/routing";
import { apiGet } from "@/lib/session";
import type { MomentsPage } from "@/lib/videos";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "moments" });
  return { title: t("title") };
}

export default async function Moments({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale as Locale);
  // lecture côté serveur : session vérifiée à chaque navigation, et première liste sans attendre
  const { data } = await apiGet<MomentsPage>(`/me/videos/${Number(id)}/moments`);
  return <MomentPicker videoId={Number(id)} initial={data ?? null} />;
}
