import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

const LINKS = [["/mentions-legales", "mentions"], ["/cgv", "terms"], ["/confidentialite", "privacy"]] as const;

/** Liens vers les pages légales, au pied de toutes les pages (accueil, connexion, backoffice, pages légales). */
export default function LegalLinks({ className }: { className?: string }) {
  const t = useTranslations("legal.links");
  return (
    <nav aria-label={t("aria")} className={cn("text-sm", className)}>
      <ul className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {LINKS.map(([href, key]) => (
          <li key={key}>
            <Link href={href}
              className="inline-flex min-h-10 items-center rounded-sm text-ink-muted underline-offset-4 outline-none hover:text-ink hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-8">
              {t(key)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
