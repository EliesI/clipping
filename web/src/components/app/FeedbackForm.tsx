"use client";
import { useForm, useWatch, Controller } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import { BACKEND } from "@/lib/api";

const MAX = 2000;
const schema = z.object({
  kind: z.enum(["bug", "idea"]),
  message: z.string().trim().min(10, "messageTooShort").max(MAX, "messageTooLong"),
});

/** Adresse interne d'où vient la personne (même origine, hors page d'aide elle-même), sinon null. */
function internalReferrer(current: string): string | null {
  try {
    if (!document.referrer) return null;
    const u = new URL(document.referrer);
    if (u.origin !== location.origin || u.pathname === current) return null;
    return u.pathname;
  } catch {
    return null;
  }
}

/** `page` : repli quand aucune page précédente interne n'est connue (adresse de la page d'aide). */
export default function FeedbackForm({ page }: { page: string }) {
  const t = useTranslations("help.feedback");
  const te = useTranslations("errors");
  const { register, control, handleSubmit, reset, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { kind: "bug" as "bug" | "idea", message: "" },
  });
  const count = useWatch({ control, name: "message" }).length;

  async function submit(v: z.output<typeof schema>) {
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/feedback`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: v.kind, message: v.message, page: internalReferrer(page) ?? page }),
      });
    } catch {
      toast.error(te("unreachable"));
      return;
    }
    if (!r.ok) { toast.error(r.status === 429 ? te("tooManyAttempts") : te("generic")); return; }
    reset({ kind: v.kind, message: "" });
    toast.success(t("sent"));
  }

  const err = errors.message?.message as "messageTooShort" | "messageTooLong" | undefined;
  return (
    <form onSubmit={handleSubmit(submit)} noValidate className="flex max-w-2xl flex-col gap-5">
      <Controller control={control} name="kind" render={({ field }) => (
        <RadioGroup value={field.value} onValueChange={field.onChange} aria-label={t("kind")} className="flex flex-wrap gap-x-6 gap-y-2">
          {(["bug", "idea"] as const).map((k) => (
            <div key={k} className="flex min-h-10 items-center gap-3">
              <RadioGroupItem id={`feedback-${k}`} value={k} />
              <Label htmlFor={`feedback-${k}`} className="cursor-pointer">{t(k)}</Label>
            </div>
          ))}
        </RadioGroup>
      )} />
      <div className="flex flex-col gap-2">
        <Label htmlFor="feedback-message">{t("message")}</Label>
        <Textarea id="feedback-message" rows={5} placeholder={t("placeholder")}
          aria-invalid={err ? true : undefined} aria-describedby={err ? "feedback-error" : "feedback-count"}
          {...register("message")} />
        <div className="flex justify-between gap-3 text-sm">
          {err ? <p id="feedback-error" className="text-danger-ink">{te(err)}</p> : <span />}
          <span id="feedback-count" className="text-ink-muted tabular-nums">{t("counter", { count: String(count), max: String(MAX) })}</span>
        </div>
      </div>
      <Button type="submit" disabled={isSubmitting} className="w-full sm:w-fit">{t("submit")}</Button>
    </form>
  );
}
