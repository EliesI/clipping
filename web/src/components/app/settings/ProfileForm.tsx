"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { usePathname, useRouter } from "@/i18n/navigation";
import { routing, type Locale } from "@/i18n/routing";
import { BACKEND } from "@/lib/api";

/** Profil : e-mail en lecture seule et langue préférée (enregistrée sur le compte, puis la page est rechargée dans cette langue). */
export default function ProfileForm({ email }: { email: string }) {
  const t = useTranslations("settings.profile");
  const te = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const query = Object.fromEntries(useSearchParams().entries());
  const [busy, setBusy] = useState(false);

  async function change(next: string) {
    if (next === locale || busy) return;
    setBusy(true);
    try {
      const r = await fetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ locale: next }),
      });
      if (!r.ok) throw new Error(String(r.status));
    } catch {
      toast.error(te("generic"));
      setBusy(false);
      return;
    }
    // @ts-expect-error -- pathname est celui de la page courante (sans paramètre dynamique)
    router.replace({ pathname, query }, { locale: next as Locale });
    setBusy(false);
  }

  return (
    <div className="flex max-w-md flex-col gap-5">
      <div className="flex flex-col gap-2">
        <Label htmlFor="profile-email">{t("email")}</Label>
        <Input id="profile-email" type="email" value={email} readOnly aria-describedby="profile-email-hint" />
        <p id="profile-email-hint" className="text-sm text-ink-muted">{t("emailHint")}</p>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="profile-locale">{t("locale")}</Label>
        <Select value={locale} onValueChange={change} disabled={busy}>
          <SelectTrigger id="profile-locale" aria-describedby="profile-locale-hint" className="w-full sm:w-64">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {routing.locales.map((l) => <SelectItem key={l} value={l}>{t(l)}</SelectItem>)}
          </SelectContent>
        </Select>
        <p id="profile-locale-hint" className="text-sm text-ink-muted">{t("localeHint")}</p>
      </div>
    </div>
  );
}
