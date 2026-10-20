// Côté serveur : sections des pages légales, à partir des messages `legal.*` et de GET /legal (config/legal.yaml).
import { getLocale, getTranslations } from "next-intl/server";
import type { LegalSection } from "@/components/legal/LegalDocument";
import { BRAND } from "@/config/brand";
import type { Legal } from "./session";

export const MENTIONS = ["editor", "publication", "hosting", "contact", "ip", "data"] as const;
export const TERMS = ["purpose", "service", "account", "plans", "credits", "payment", "planChanges", "withdrawal",
  "content", "acceptableUse", "availability", "liability", "changes", "law", "mediation", "contact"] as const;
export const PRIVACY = ["controller", "data", "tiktok", "purposes", "retention", "processors", "transfers", "security",
  "rights", "cookies"] as const;

/** Téléphone saisi au format français (07 86 88 19 09) : lien tel: et texte affiché ; format international en anglais. */
export function phoneParts(telephone: string, locale: string) {
  const digits = telephone.replace(/\D/g, "");
  const intl = `+33${digits.slice(1)}`;
  const text = locale.startsWith("fr") ? telephone : `+33 ${digits.slice(1).replace(/(\d)(\d{2})(\d{2})(\d{2})(\d{2})/, "$1 $2 $3 $4 $5")}`;
  return { text, href: `tel:${intl}` };
}

export function legalValues(l: Legal) {
  const e = l.editeur;
  return { product: BRAND.name, site: "clipy.fr", name: e.denomination, form: e.forme, siren: e.siren,
           siret: e.siret, address: e.adresse, email: e.email_contact, director: e.directeur_publication,
           vat: e.tva, mediatorName: l.mediateur.nom ?? "", mediatorSite: l.mediateur.site ?? "" };
}

/** La section « Médiation » n'apparaît qu'une fois le médiateur renseigné dans config/legal.yaml. */
export function termsKeys(l: Legal) {
  return TERMS.filter((k) => k !== "mediation" || !!l.mediateur.nom);
}

const paragraphs = (body: string) => body.split("\n\n");

export async function mentionsSections(l: Legal): Promise<LegalSection[]> {
  const [t, th, tl, locale] = await Promise.all([getTranslations("legal.mentions.sections"), getTranslations("legal.hosts"),
    getTranslations("legal"), getLocale()]);
  const v = legalValues(l);
  const phone = { label: tl("phone"), ...phoneParts(l.editeur.telephone, locale) };
  return MENTIONS.map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)),
    phone: k === "editor" || k === "contact" ? phone : undefined,
    hosts: k === "hosting" ? l.hebergeurs.map((h) => ({ ...h, role: th(h.id) })) : undefined }));
}

export async function termsSections(l: Legal): Promise<LegalSection[]> {
  const [t, tl, locale] = await Promise.all([getTranslations("legal.terms.sections"), getTranslations("legal"), getLocale()]);
  const v = legalValues(l);
  const phone = { label: tl("phone"), ...phoneParts(l.editeur.telephone, locale) };
  return termsKeys(l).map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)),
    phone: k === "contact" ? phone : undefined }));
}

export async function privacySections(l: Legal): Promise<LegalSection[]> {
  const t = await getTranslations("legal.privacy.sections");
  const v = legalValues(l);
  return PRIVACY.map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)) }));
}
