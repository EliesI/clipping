"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

type ErrorKey = "passwordTooShort" | "passwordTooLong" | "passwordMismatch" | "currentRequired";

const base = {
  next: z.string().min(8, "passwordTooShort").max(128, "passwordTooLong"),
  confirm: z.string(),
};
const match = { path: ["confirm"], message: "passwordMismatch" };
const schema = z.object({ current: z.string().min(1, "currentRequired"), ...base })
  .refine((v) => v.next === v.confirm, match);
// compte créé par Google, sans mot de passe : « Définir un mot de passe », sans l'ancien
const setSchema = z.object({ current: z.string(), ...base }).refine((v) => v.next === v.confirm, match);

const EMPTY = { current: "", next: "", confirm: "" };

/** Changement de mot de passe. L'API répond 400 (et non 401, qui renverrait à la connexion) si l'ancien est faux.
 *  Sécurité (comme AuthForm) : `method="post"` et bouton désactivé avant l'hydratation : un envoi natif ne met
 *  jamais les mots de passe dans l'adresse. */
export default function PasswordForm({ hasPassword: initial = true }: { hasPassword?: boolean }) {
  // compte créé par Google : faux jusqu'à ce qu'un mot de passe soit défini (l'ancien est demandé ensuite)
  const [hasPassword, setHasPassword] = useState(initial);
  const t = useTranslations("settings.security");
  const te = useTranslations("errors");
  const [error, setError] = useState<string | null>(null);
  const hydrated = useHydrated();
  const { register, handleSubmit, reset, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(hasPassword ? schema : setSchema), defaultValues: EMPTY,
  });

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit(v: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/password`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(hasPassword ? { current_password: v.current, new_password: v.next } : { new_password: v.next }),
      });
    } catch {
      return fail(te("unreachable"));
    }
    if (r.status === 400 || r.status === 401) return fail(te("currentPasswordWrong"));
    if (r.status === 429) return fail(te("tooManyAttempts"));
    if (!r.ok) return fail(te("generic"));
    reset(EMPTY);
    toast.success(t(hasPassword ? "done" : "setDone"));
    setHasPassword(true);
  }

  const fieldError = (key: string | undefined) => (key ? te(key as ErrorKey) : null);
  const nextError = fieldError(errors.next?.message);
  const confirmError = fieldError(errors.confirm?.message);
  const currentError = fieldError(errors.current?.message);

  return (
    <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex max-w-md flex-col gap-5">
      {!hasPassword && (
        <div className="flex flex-col gap-1">
          <h3 className="font-medium text-ink">{t("setTitle")}</h3>
          <p className="text-sm text-ink-muted">{t("setText")}</p>
        </div>
      )}
      {hasPassword && <div className="flex flex-col gap-2">
        <Label htmlFor="pw-current">{t("current")}</Label>
        <Input id="pw-current" type="password" autoComplete="current-password"
          aria-invalid={currentError ? true : undefined} aria-describedby={currentError ? "pw-current-error" : undefined}
          {...register("current")} />
        {currentError && <p id="pw-current-error" className="text-sm text-danger-ink">{currentError}</p>}
      </div>}
      <div className="flex flex-col gap-2">
        <Label htmlFor="pw-new">{t("new")}</Label>
        <Input id="pw-new" type="password" autoComplete="new-password"
          aria-invalid={nextError ? true : undefined}
          aria-describedby={nextError ? "pw-new-error" : "pw-new-hint"} {...register("next")} />
        {nextError
          ? <p id="pw-new-error" className="text-sm text-danger-ink">{nextError}</p>
          : <p id="pw-new-hint" className="text-sm text-ink-muted">{t("newHint")}</p>}
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="pw-confirm">{t("confirm")}</Label>
        <Input id="pw-confirm" type="password" autoComplete="new-password"
          aria-invalid={confirmError ? true : undefined} aria-describedby={confirmError ? "pw-confirm-error" : undefined}
          {...register("confirm")} />
        {confirmError && <p id="pw-confirm-error" role="alert" className="text-sm text-danger-ink">{confirmError}</p>}
      </div>
      <Button type="submit" disabled={!hydrated || isSubmitting} className="w-full sm:w-fit">{t(hasPassword ? "submit" : "setSubmit")}</Button>
      {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
    </form>
  );
}
