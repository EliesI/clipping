"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

type ErrorKey = "passwordTooShort" | "passwordTooLong" | "passwordMismatch";
const schema = z.object({
  password: z.string().min(8, "passwordTooShort").max(128, "passwordTooLong"),
  confirm: z.string(),
}).refine((v) => v.password === v.confirm, { path: ["confirm"], message: "passwordMismatch" });
const LINK = "inline-flex min-h-10 items-center justify-center rounded-sm text-sm font-medium text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus";

/** Nouveau mot de passe à partir du lien reçu (usage unique, 1 h) ; toutes les sessions sont fermées. */
export default function ResetPasswordForm({ token }: { token: string }) {
  const t = useTranslations("auth.reset");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<{ text: string; renew: boolean } | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { password: "", confirm: "" },
  });

  async function submit({ password }: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/password/reset`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, new_password: password }),
      });
    } catch {
      return setError({ text: te("unreachable"), renew: false });
    }
    if (r.status === 204) return setDone(true);
    if (r.status === 429) return setError({ text: te("tooManyAttempts"), renew: false });
    let code: unknown = null;
    try { code = (await r.json())?.detail?.code; } catch { /* corps illisible */ }
    if (code === "expired_token") return setError({ text: te("expiredToken"), renew: true });
    if (code === "invalid_token") return setError({ text: te("invalidToken"), renew: true });
    setError({ text: te("generic"), renew: false });
  }

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("done")}</p>
        <Link href="/connexion" className={LINK}>{t("toLogin")}</Link>
      </div>
    );
  }
  const fieldError = (k?: string) => (k ? te(k as ErrorKey) : null);
  const pwError = fieldError(errors.password?.message);
  const confirmError = fieldError(errors.confirm?.message);
  return (
    <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex flex-col gap-4">
      <Field data-invalid={pwError ? true : undefined}>
        <FieldLabel htmlFor="reset-password">{t("password")}</FieldLabel>
        <Input id="reset-password" type="password" autoComplete="new-password" aria-invalid={pwError ? true : undefined}
          aria-describedby={pwError ? "reset-password-error" : "reset-password-hint"} {...register("password")} />
        {pwError ? <FieldError id="reset-password-error" role={undefined}>{pwError}</FieldError>
          : <FieldDescription id="reset-password-hint">{t("passwordHint")}</FieldDescription>}
      </Field>
      <Field data-invalid={confirmError ? true : undefined}>
        <FieldLabel htmlFor="reset-confirm">{t("confirm")}</FieldLabel>
        <Input id="reset-confirm" type="password" autoComplete="new-password" aria-invalid={confirmError ? true : undefined}
          aria-describedby={confirmError ? "reset-confirm-error" : undefined} {...register("confirm")} />
        {confirmError && <FieldError id="reset-confirm-error" role={undefined}>{confirmError}</FieldError>}
      </Field>
      <Button type="submit" size="lg" disabled={!hydrated || isSubmitting} className="w-full">{t("submit")}</Button>
      {error && (
        <div className="flex flex-col gap-2">
          <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error.text}</p>
          {error.renew && <Link href="/mot-de-passe-oublie" className={LINK}>{t("requestNew")}</Link>}
        </div>
      )}
    </form>
  );
}
