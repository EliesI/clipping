"use client";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { BACKEND, invalidFields } from "@/lib/api";
import { withLocale } from "@/lib/nav";
import { useHydrated } from "@/lib/useHydrated";
import { applyCleanUsername, usernameSchema } from "@/lib/username";
import GoogleButton from "./auth/GoogleButton";
import Logo from "./Logo";
import UsernameField from "./UsernameField";

/** Codes `?erreur=` posés par l'API au retour de Google (clipfactory/api/google.py). */
export const GOOGLE_ERRORS = ["google_denied", "google_state", "google_failed", "google_unverified", "google_conflict",
  "rate_limited"] as const;
export type GoogleError = (typeof GOOGLE_ERRORS)[number];

const STATUS_KEY = { 401: "badCredentials", 429: "tooManyAttempts" } as const;
type ErrorKey = "emailInvalid" | "emailTooLong" | "passwordTooShort" | "passwordTooLong" | "usernameInvalid"
  | "usernameTaken" | "usernameRejected" | "passwordRejected" | "termsRequired" | "passwordsDontMatch";

const INLINE_LINK = "rounded-sm font-medium text-accent-ink underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-focus";

const base = {
  email: z.string().trim().toLowerCase().pipe(z.email("emailInvalid").max(254, "emailTooLong")),
  password: z.string().min(8, "passwordTooShort").max(128, "passwordTooLong"),
};
// la connexion se fait par e-mail : le pseudo n'est demandé (et validé) qu'à l'inscription
const loginSchema = z.object({ ...base, confirm: z.string(), username: z.string(), terms: z.boolean() });
const signupSchema = z.object({ ...base, confirm: z.string(), username: usernameSchema, terms: z.boolean().refine((v) => v, "termsRequired") })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "passwordsDontMatch" });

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

/** Code d'erreur de l'API (`{"detail": {"code": …}}`), null sinon. */
async function errorCode(r: Response): Promise<string | null> {
  try {
    const code = (await r.json())?.detail?.code;
    return typeof code === "string" ? code : null;
  } catch {
    return null;
  }
}

/** Formulaire du bloc shadcn login-04 / signup-04. `suite` : chemin de retour déjà filtré par safeNext.
 *  Sécurité : `method="post"` (sans `action` : la page elle-même) et bouton désactivé tant que la page n'est pas
 *  hydratée. Un envoi natif avant hydratation ne met donc jamais l'e-mail ni le mot de passe dans l'adresse. */
export default function AuthForm({ mode, suite, google = false, initialError = null, onDone = (url) => location.assign(url) }: {
  mode: "signup" | "login"; suite: string; google?: boolean; initialError?: GoogleError | null;
  onDone?: (url: string) => void;
}) {
  const t = useTranslations("auth");
  const te = useTranslations("errors");
  const tc = useTranslations("common");
  const locale = useLocale();
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(initialError ? te(initialError) : null);
  const signup = mode === "signup";
  const { register, control, handleSubmit, watch, setError: setFieldError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(signup ? signupSchema : loginSchema), defaultValues: { email: "", password: "", confirm: "", username: "", terms: false },
  });

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit({ email, password, username }: z.output<typeof signupSchema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/${mode}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(signup ? { email, password, username, accept_terms: true, locale } : { email, password }),
      });
    } catch {
      return fail(te("unreachable"));
    }
    if (!r.ok) {
      if (signup && r.status === 409) {
        if ((await errorCode(r)) === "username_taken") {
          setFieldError("username", { message: "usernameTaken" });
          return fail(te("usernameTaken"));
        }
        return fail(te("emailTaken"));
      }
      if (signup && r.status === 422) {
        // formats déjà vérifiés ici : on n'attribue l'erreur qu'au champ réellement refusé par l'API
        const fields = await invalidFields(r);
        if (fields.includes("accept_terms")) {
          setFieldError("terms", { message: "termsRequired" });
          return fail(te("termsRequired"));
        }
        if (fields.includes("username")) {
          setFieldError("username", { message: "usernameRejected" });
          return fail(te("usernameRejected"));
        }
        if (fields.includes("password")) {
          setFieldError("password", { message: "passwordRejected" });
          return fail(te("passwordRejected"));
        }
        if (fields.includes("email")) {
          setFieldError("email", { message: "emailInvalid" });
          return fail(te("emailInvalid"));
        }
        return fail(te("generic"));
      }
      if (!signup && r.status === 401 && (await errorCode(r)) === "google_account") return fail(te("googleAccount"));
      return fail(te(STATUS_KEY[r.status as keyof typeof STATUS_KEY] ?? "generic"));
    }
    let target = suite;
    if (!signup && !hasLocaleCookie()) {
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
  const confirmError = fieldError(errors.confirm?.message);
  const usernameError = fieldError(errors.username?.message);
  const termsError = fieldError(errors.terms?.message);
  const username = register("username");

  return (
    <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex flex-col justify-center p-6 md:p-8">
      <FieldGroup className="gap-6">
        <div className="flex flex-col items-center gap-2 text-center">
          <Link href="/" aria-label={tc("home")}
            className="mb-2 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus md:hidden">
            <Logo className="text-2xl" />
          </Link>
          <h1 className="font-heading text-2xl font-bold text-ink">{signup ? t("signupTitle") : t("loginHeading")}</h1>
          <p className="text-sm text-balance text-ink-muted">{signup ? t("signupSubtitle") : t("loginSubtitle")}</p>
        </div>
        {google && (
          <>
            <GoogleButton suite={suite} locale={locale} label={t("google")} />
            <div className="flex items-center gap-3 text-sm text-ink-muted" aria-hidden="true">
              <span className="h-px flex-1 bg-border" />{t("or")}<span className="h-px flex-1 bg-border" />
            </div>
          </>
        )}
        <Field data-invalid={emailError ? true : undefined}>
          <FieldLabel htmlFor="auth-email">{t("email")}</FieldLabel>
          <Input id="auth-email" type="email" autoComplete="email" inputMode="email" maxLength={254}
            placeholder={t("emailPlaceholder")}
            aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? "auth-email-error" : undefined}
            {...register("email")} />
          {emailError && <FieldError id="auth-email-error" role={undefined}>{emailError}</FieldError>}
        </Field>
        {signup && (
          <UsernameField id="auth-username" label={t("username")} hint={t("usernameHint")} value={watch("username")}
            error={usernameError} name={username.name} ref={username.ref} onBlur={username.onBlur}
            onChange={(e) => { applyCleanUsername(e.target); return username.onChange(e); }} />
        )}
        <Field data-invalid={passwordError ? true : undefined}>
          <FieldLabel htmlFor="auth-password">{t("password")}</FieldLabel>
          <Input id="auth-password" type="password" autoComplete={signup ? "new-password" : "current-password"}
            aria-invalid={passwordError ? true : undefined}
            aria-describedby={passwordError ? "auth-password-error" : signup ? "auth-password-hint" : undefined}
            {...register("password")} />
          {passwordError
            ? <FieldError id="auth-password-error" role={undefined}>{passwordError}</FieldError>
            : signup && <FieldDescription id="auth-password-hint">{t("passwordHint")}</FieldDescription>}
          {!signup && (
            <Link href="/mot-de-passe-oublie"
              className="inline-flex min-h-10 w-fit items-center self-end rounded-sm text-sm text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-0">
              {t("forgotLink")}
            </Link>
          )}
        </Field>
        {signup && (
          <Field data-invalid={confirmError ? true : undefined}>
            <FieldLabel htmlFor="auth-confirm">{t("confirmPassword")}</FieldLabel>
            <Input id="auth-confirm" type="password" autoComplete="new-password"
              aria-invalid={confirmError ? true : undefined} aria-describedby={confirmError ? "auth-confirm-error" : undefined}
              {...register("confirm")} />
            {confirmError && <FieldError id="auth-confirm-error" role={undefined}>{confirmError}</FieldError>}
          </Field>
        )}
        {signup && (
          <Field orientation="horizontal" className="items-start" data-invalid={termsError ? true : undefined}>
            <Controller name="terms" control={control} render={({ field }) => (
              <Checkbox id="auth-terms" checked={field.value} onBlur={field.onBlur}
                onCheckedChange={(v) => field.onChange(v === true)}
                className="mt-0.5 max-md:after:-inset-3.5"
                aria-invalid={termsError ? true : undefined}
                aria-describedby={termsError ? "auth-terms-error" : undefined} />
            )} />
            <div className="flex flex-col gap-1">
              <FieldLabel htmlFor="auth-terms" className="block w-full text-sm font-normal leading-snug">
                {t.rich("terms", {
                  terms: (c) => <Link href="/cgv" target="_blank" className={INLINE_LINK}>{c}</Link>,
                  privacy: (c) => <Link href="/confidentialite" target="_blank" className={INLINE_LINK}>{c}</Link>,
                })}
              </FieldLabel>
              {termsError && <FieldError id="auth-terms-error" role={undefined}>{termsError}</FieldError>}
            </div>
          </Field>
        )}
        <Field>
          <Button type="submit" size="lg" disabled={!hydrated || isSubmitting} className="w-full">
            {signup ? t("submitSignup") : t("submitLogin")}
          </Button>
        </Field>
        {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
        <FieldDescription className="text-center">
          {signup ? t("hasAccount") : t("noAccount")}{" "}
          <Link href={{ pathname: signup ? "/connexion" : "/inscription", query: { suite } }}
            className="inline-flex min-h-10 items-center rounded-sm px-1 font-medium text-accent-ink underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-focus md:min-h-0">
            {signup ? t("toLogin") : t("toSignup")}
          </Link>
        </FieldDescription>
      </FieldGroup>
    </form>
  );
}
