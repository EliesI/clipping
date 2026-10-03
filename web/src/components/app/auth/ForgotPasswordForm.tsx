"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

const schema = z.object({ email: z.string().trim().toLowerCase().pipe(z.email("emailInvalid").max(254, "emailTooLong")) });

/** Demande d'un lien de réinitialisation ; même réponse que le compte existe ou non. */
export default function ForgotPasswordForm() {
  const t = useTranslations("auth");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { email: "" },
  });

  async function submit({ email }: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/password/forgot`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
      });
    } catch {
      return setError(te("unreachable"));
    }
    if (r.status === 429) return setError(te("tooManyAttempts"));
    if (!r.ok) return setError(te("generic"));
    setSent(true);
  }

  const emailError = errors.email?.message ? te(errors.email.message as "emailInvalid" | "emailTooLong") : null;
  return (
    <div className="flex flex-col gap-4">
      {sent ? (
        <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("forgot.sent")}</p>
      ) : (
        <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex flex-col gap-4">
          <Field data-invalid={emailError ? true : undefined}>
            <FieldLabel htmlFor="forgot-email">{t("email")}</FieldLabel>
            <Input id="forgot-email" type="email" autoComplete="email" inputMode="email" maxLength={254}
              aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? "forgot-email-error" : undefined}
              {...register("email")} />
            {emailError && <FieldError id="forgot-email-error" role={undefined}>{emailError}</FieldError>}
          </Field>
          <Button type="submit" size="lg" disabled={!hydrated || isSubmitting} className="w-full">{t("forgot.submit")}</Button>
          {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
        </form>
      )}
      <Link href="/connexion"
        className="inline-flex min-h-10 items-center justify-center rounded-sm text-sm font-medium text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus">
        {t("forgot.back")}
      </Link>
    </div>
  );
}
