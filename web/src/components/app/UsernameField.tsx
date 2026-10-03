"use client";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { type Availability, fetchAvailability, isUsername } from "@/lib/username";

export const AVAILABILITY_DELAY = 400;

/** Disponibilité du pseudo saisi, vérifiée ~400 ms après la dernière frappe (null : rien à afficher). `unchanged` :
 *  pseudo actuel du compte (Paramètres), pas de vérification. Format invalide : réponse locale, sans appel. */
export function useAvailability(value: string, unchanged?: string): Availability | null {
  const [result, setResult] = useState<{ value: string; status: Availability | null } | null>(null);
  const skip = !value || value === unchanged;
  useEffect(() => {
    if (skip) return;
    const ctrl = new AbortController();
    const timer = setTimeout(async () => {
      const status = isUsername(value) ? await fetchAvailability(value, ctrl.signal) : "invalid";
      if (!ctrl.signal.aborted) setResult({ value, status });
    }, AVAILABILITY_DELAY);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [value, skip]);
  if (skip) return null;
  return result?.value === value ? result.status : "checking";
}

const TONE: Record<Availability, string> = {
  checking: "text-ink-muted", available: "text-success-ink", taken: "text-danger-ink", invalid: "text-danger-ink",
  reserved: "text-danger-ink",
};

/** Champ « Pseudo » : préfixe @ affiché, saisie en minuscules (faite par l'appelant), message sous le champ : erreur
 *  du formulaire, sinon disponibilité, sinon aide. */
export default function UsernameField({ id, label, value, error, unchanged, hint, className, ...input }:
  Omit<React.ComponentProps<"input">, "id" | "value"> & {
    id: string; label: string; value: string; error: string | null; unchanged?: string; hint?: string;
  }) {
  const t = useTranslations("auth.usernameStatus");
  const status = useAvailability(value, unchanged);
  const message = error ?? (status ? t(status, { username: value }) : hint ?? null);
  const invalid = Boolean(error) || (status !== null && TONE[status] === "text-danger-ink");
  return (
    <Field data-invalid={error ? true : undefined} className={className}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <div className="relative">
        <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-ink-muted">@</span>
        <Input id={id} type="text" inputMode="text" autoComplete="nickname" autoCapitalize="none" autoCorrect="off"
          spellCheck={false} maxLength={24} className="pl-7" aria-invalid={invalid || undefined}
          aria-describedby={message ? `${id}-message` : undefined} {...input} />
      </div>
      {/* annoncé aux lecteurs d'écran à chaque changement (disponible, déjà pris…) */}
      <p id={`${id}-message`} aria-live="polite"
        className={cn("min-h-5 text-sm", error ? "text-danger-ink" : status ? TONE[status] : "text-ink-muted")}>
        {message}
      </p>
    </Field>
  );
}
