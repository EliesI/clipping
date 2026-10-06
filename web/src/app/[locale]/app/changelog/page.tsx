import type { Metadata } from "next";
import { getFormatter, getTranslations, setRequestLocale } from "next-intl/server";
import MarkSeen from "@/components/app/changelog/MarkSeen";
import ReleaseNotes from "@/components/app/changelog/ReleaseNotes";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import type { ChangelogPage } from "@/lib/changelog";
import { apiGet } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "changelog" });
  return { title: t("title") };
}

/** Notes de version : toutes les versions, la plus récente en premier. */
export default async function Changelog({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale as Locale);
  const [{ data }, t, format] = await Promise.all([
    apiGet<ChangelogPage>(`/me/changelog?locale=${locale}`), getTranslations("changelog"), getFormatter(),
  ]);
  const releases = data?.releases ?? [];
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle")} />
      {releases[0] && <MarkSeen version={releases[0].version} />}
      {releases.length === 0 ? <p className="text-sm text-ink-muted">{t("empty")}</p> : (
        <ol className="flex flex-col gap-4">
          {releases.map((r) => (
            <li key={r.version} className="rounded-lg border border-border bg-surface p-5">
              <ReleaseNotes release={r}
                dateLabel={format.dateTime(new Date(r.date), { day: "numeric", month: "long", year: "numeric" })} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
