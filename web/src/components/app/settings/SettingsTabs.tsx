"use client";
import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRouter } from "@/i18n/navigation";
import { SETTINGS_TABS, type SettingsTab } from "@/lib/settings";

/** Onglets des paramètres, reflétés dans l'adresse (`?onglet=`) ; `hidden` : onglets absents pour ce compte. */
export default function SettingsTabs({ tab, panels, hidden = [] }: {
  tab: SettingsTab; panels: Record<SettingsTab, ReactNode>; hidden?: SettingsTab[];
}) {
  const tabs = SETTINGS_TABS.filter((k) => !hidden.includes(k));
  const t = useTranslations("settings");
  const router = useRouter();
  return (
    <Tabs value={tab} onValueChange={(v) => router.replace({ pathname: "/app/settings", query: { onglet: v } }, { scroll: false })}>
      <div data-scroll-x className="max-w-full overflow-x-auto">
        <TabsList aria-label={t("tabsLabel")}>
          {tabs.map((k) => <TabsTrigger key={k} value={k} className="px-4">{t(`tabs.${k}`)}</TabsTrigger>)}
        </TabsList>
      </div>
      {tabs.map((k) => (
        <TabsContent key={k} value={k} className="mt-4 rounded-lg border border-border bg-surface p-4 md:p-6">
          <h2 className="font-heading text-lg font-bold text-ink">{t(`${k}.title`)}</h2>
          <p className="mt-1 mb-5 text-sm text-ink-muted">{t(`${k}.text`)}</p>
          {panels[k]}
        </TabsContent>
      ))}
    </Tabs>
  );
}
