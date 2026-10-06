import { redirect } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

/** Ancienne page d'un clip : le détail s'ouvre maintenant en fenêtre dans « Mes clips » (liens des e-mails, du
 *  tableau de bord et du retour de l'éditeur redirigés). */
export default async function ClipPage({ params }: Props) {
  const { locale, id } = await params;
  redirect({ href: /^\d+$/.test(id) ? { pathname: "/app/clips", query: { clip: id } } : "/app/clips", locale: locale as Locale });
}
