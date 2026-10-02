"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { applyTheme, type ThemeChoice } from "@/lib/theme";

const CHOICES: { value: ThemeChoice; key: "themeLight" | "themeDark" | "themeSystem" }[] = [
  { value: "light", key: "themeLight" }, { value: "dark", key: "themeDark" }, { value: "system", key: "themeSystem" },
];

/** Thème du site : appliqué tout de suite et gardé dans le cookie `theme` (valeur initiale lue côté serveur). */
export default function AppearanceForm({ initial }: { initial: ThemeChoice }) {
  const t = useTranslations("settings.appearance");
  const tc = useTranslations("common");
  const [choice, setChoice] = useState<ThemeChoice>(initial);
  return (
    <RadioGroup value={choice} aria-label={t("title")}
      onValueChange={(v) => { const c = v as ThemeChoice; setChoice(c); applyTheme(c); }}>
      {CHOICES.map(({ value, key }) => (
        <div key={value} className="flex min-h-10 items-center gap-3">
          <RadioGroupItem id={`theme-${value}`} value={value} />
          <Label htmlFor={`theme-${value}`} className="flex-1 cursor-pointer self-stretch">{tc(key)}</Label>
        </div>
      ))}
    </RadioGroup>
  );
}
