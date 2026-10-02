"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { z } from "zod";
import UsernameField from "@/components/app/UsernameField";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { usePathname, useRouter } from "@/i18n/navigation";
import { routing, type Locale } from "@/i18n/routing";
import { BACKEND, invalidFields } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";
import { applyCleanUsername, DISPLAY_NAME_MAX, displayNameSchema, usernameSchema } from "@/lib/username";

type ErrorKey = "usernameInvalid" | "usernameTaken" | "usernameRejected" | "displayNameTooLong" | "displayNameInvalid";
const schema = z.object({ username: usernameSchema, displayName: displayNameSchema });

/** Profil : pseudo et nom affiché (bouton Enregistrer), e-mail en lecture seule, langue préférée (enregistrée sur le
 *  compte dès le choix, puis la page est rechargée dans cette langue). */
export default function ProfileForm({ email, username, displayName }: {
  email: string; username: string; displayName: string | null;
}) {
  const t = useTranslations("settings.profile");
  const te = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const query = Object.fromEntries(useSearchParams().entries());
  const hydrated = useHydrated();
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(username);
  const { register, handleSubmit, watch, reset, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { username, displayName: displayName ?? "" },
  });

  async function save(v: z.output<typeof schema>) {
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: v.username, display_name: v.displayName || null }),
      });
    } catch {
      toast.error(te("unreachable"));
      return;
    }
    if (r.status === 409) {
      setError("username", { message: "usernameTaken" });
      return;
    }
    if (r.status === 422) {
      // formats vérifiés ici : on n'attribue l'erreur qu'au champ réellement refusé par l'API
      const fields = await invalidFields(r);
      if (fields.includes("username")) setError("username", { message: "usernameRejected" });
      else if (fields.includes("display_name")) setError("displayName", { message: "displayNameInvalid" });
      else toast.error(te("generic"));
      return;
    }
    if (!r.ok) {
      toast.error(te("generic"));
      return;
    }
    const me = (await r.json().catch(() => null)) as { username?: string; display_name?: string | null } | null;
    const next = { username: me?.username ?? v.username, displayName: me?.display_name ?? (v.displayName || "") };
    setSaved(next.username);
    reset(next);
    toast.success(t("saved"));
    router.refresh(); // barre latérale et accueil relisent le nom
  }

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

  const fieldError = (key: string | undefined) => (key ? te(key as ErrorKey) : null);
  const usernameError = fieldError(errors.username?.message);
  const displayNameError = fieldError(errors.displayName?.message);
  const usernameReg = register("username");

  return (
    <div className="flex max-w-md flex-col gap-8">
      <form onSubmit={handleSubmit(save)} method="post" noValidate className="flex flex-col gap-5">
        <UsernameField id="profile-username" label={t("username")} hint={t("usernameHint")} value={watch("username")}
          unchanged={saved} error={usernameError} name={usernameReg.name} ref={usernameReg.ref}
          onBlur={usernameReg.onBlur}
          onChange={(e) => { applyCleanUsername(e.target); return usernameReg.onChange(e); }} />
        <div className="flex flex-col gap-2">
          <Label htmlFor="profile-display-name">{t("displayName")}</Label>
          <Input id="profile-display-name" type="text" autoComplete="name" maxLength={DISPLAY_NAME_MAX}
            aria-invalid={displayNameError ? true : undefined}
            aria-describedby={displayNameError ? "profile-display-name-error" : "profile-display-name-hint"}
            {...register("displayName")} />
          {displayNameError
            ? <p id="profile-display-name-error" className="text-sm text-danger-ink">{displayNameError}</p>
            : <p id="profile-display-name-hint" className="text-sm text-ink-muted">{t("displayNameHint")}</p>}
        </div>
        <Button type="submit" disabled={!hydrated || isSubmitting} className="w-full sm:w-fit">{t("save")}</Button>
      </form>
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
