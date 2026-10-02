"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { BACKEND } from "@/lib/api";
import { withLocale } from "@/lib/nav";

const STATUS_KEY = { 409: "emailTaken", 401: "badCredentials", 429: "tooManyAttempts" } as const;
type ErrorKey = "emailInvalid" | "emailTooLong" | "passwordTooShort" | "passwordTooLong";

const schema = z.object({
  email: z.string().trim().toLowerCase().pipe(z.email("emailInvalid").max(254, "emailTooLong")),
  password: z.string().min(8, "passwordTooShort").max(128, "passwordTooLong"),
});

const hasLocaleCookie = () => /(?:^|;\s*)NEXT_LOCALE=/.test(document.cookie);

/** Langue enregistrée sur le compte (null si inconnue). */
async function accountLocale(): Promise<Locale | null> {
  try {
    const r = await fetch(`${BACKEND}/me`);
    const l = r.ok ? (await r.json()).locale : null;
    return l === "fr" || l === "en" ? l : null;
  } catch {
    return null;
  }
}

/** `suite` : chemin de retour déjà filtré par safeNext. */
export default function AuthForm({ mode, suite, onDone = (url) => location.assign(url) }: {
  mode: "signup" | "login"; suite: string; onDone?: (url: string) => void;
}) {
  const t = useTranslations("auth");
  const te = useTranslations("errors");
  const locale = useLocale();
  const [error, setError] = useState<string | null>(null);
  const signup = mode === "signup";
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { email: "", password: "" },
  });

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit({ email, password }: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/${mode}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }),
      });
    } catch {
      return fail(te("unreachable"));
    }
    if (!r.ok) return fail(te(STATUS_KEY[r.status as keyof typeof STATUS_KEY] ?? "generic"));
    let target = suite;
    if (signup) {
      // le compte prend la langue dans laquelle il a été créé (e-mails à venir)
      await fetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ locale }),
      }).catch(() => undefined);
    } else if (!hasLocaleCookie()) {
      // aucune langue choisie sur ce navigateur : celle du compte s'applique (spec §4.6)
      const l = await accountLocale();
      if (l) {
        target = withLocale(suite, l);
        document.cookie = `NEXT_LOCALE=${l}; path=/; max-age=31536000; samesite=lax`;
      }
    }
    onDone(target);
  }

  const fieldError = (key: string | undefined) => (key ? te(key as ErrorKey) : null);
  const emailError = fieldError(errors.email?.message);
  const passwordError = fieldError(errors.password?.message);

  return (
    <form onSubmit={handleSubmit(submit)} noValidate className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <Label htmlFor="auth-email">{t("email")}</Label>
        <Input id="auth-email" type="email" autoComplete="email" inputMode="email" maxLength={254}
          aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? "auth-email-error" : undefined}
          {...register("email")} />
        {emailError && <p id="auth-email-error" className="text-sm text-danger-ink">{emailError}</p>}
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="auth-password">{t("password")}</Label>
        <Input id="auth-password" type="password" autoComplete={signup ? "new-password" : "current-password"}
          aria-invalid={passwordError ? true : undefined}
          aria-describedby={passwordError ? "auth-password-error" : signup ? "auth-password-hint" : undefined}
          {...register("password")} />
        {passwordError
          ? <p id="auth-password-error" className="text-sm text-danger-ink">{passwordError}</p>
          : signup && <p id="auth-password-hint" className="text-sm text-ink-muted">{t("passwordHint")}</p>}
      </div>
      <Button type="submit" size="lg" disabled={isSubmitting} className="w-full">
        {signup ? t("submitSignup") : t("submitLogin")}
      </Button>
      {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
      <p className="text-center text-sm text-ink-muted">
        {signup ? t("hasAccount") : t("noAccount")}{" "}
        <Link href={{ pathname: signup ? "/connexion" : "/inscription", query: { suite } }}
          className="rounded-sm font-medium text-accent-ink underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-focus outline-none">
          {signup ? t("toLogin") : t("toSignup")}
        </Link>
      </p>
    </form>
  );
}
