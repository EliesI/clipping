import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations, setRequestLocale } from "next-intl/server";
import Editor from "@/components/editor/Editor";
import type { Locale } from "@/i18n/routing";
import { sessionUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "editor" });
  return { title: t("metaTitle") };
}

// Session vérifiée à chaque navigation (sessionUser : la garde de la mise en page ne tourne qu'au chargement) ;
// l'éditeur occupe toute la zone de contenu (AppShell en
// plein écran sur …/edit). Ses données sont chargées côté client (/backend/clips/<id>/editor).
export default async function EditPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale as Locale);
  if (!/^\d+$/.test(id)) notFound();
  await sessionUser();
  return <Editor clipId={Number(id)} />;
}
