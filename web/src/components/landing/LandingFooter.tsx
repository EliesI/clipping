import { useTranslations } from "next-intl";
import Logo from "@/components/app/Logo";
import ThemeToggle from "@/components/app/ThemeToggle";
import LegalLinks from "@/components/legal/LegalLinks";
import { BRAND } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import type { ThemeChoice } from "@/lib/theme";
import { ANCHORS } from "./LandingHeader";

const LINK = "inline-flex min-h-10 items-center rounded-sm text-ink-muted outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-focus md:min-h-8";

/** Pied de page discret en colonnes : marque, produit (ancres), compte ; thème et mention en bas. */
export default function LandingFooter({ signedIn, theme }: { signedIn: boolean; theme: ThemeChoice }) {
  const t = useTranslations("landing");
  const tc = useTranslations("common");
  return (
    <footer className="border-t border-border">
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-12 text-sm sm:grid-cols-[2fr_1fr_1fr] md:px-6">
        <div className="max-w-xs">
          <Logo className="text-lg" />
          <p className="mt-3 text-ink-muted">{t("footer.tagline")}</p>
        </div>
        <nav aria-labelledby="footer-product">
          <h2 id="footer-product" className="font-medium text-ink">{t("footer.product")}</h2>
          <ul className="mt-3 flex flex-col gap-1">
            {ANCHORS.map((a) => <li key={a}><a href={`#${a}`} className={LINK}>{t(`nav.${a}`)}</a></li>)}
          </ul>
        </nav>
        <nav aria-labelledby="footer-account">
          <h2 id="footer-account" className="font-medium text-ink">{t("footer.account")}</h2>
          <ul className="mt-3 flex flex-col gap-1">
            {signedIn ? (
              <li><Link href="/app" className={LINK}>{t("myClips")}</Link></li>
            ) : (
              <>
                <li><Link href="/connexion" className={LINK}>{t("login")}</Link></li>
                <li><Link href="/inscription" className={LINK}>{t("signup")}</Link></li>
              </>
            )}
          </ul>
        </nav>
      </div>
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 border-t border-border px-4 py-4 text-sm text-ink-faint md:px-6">
        <div className="flex min-w-0 flex-col gap-1 sm:flex-row sm:items-center sm:gap-6">
          <span>{t("footer.copyright", { year: new Date().getFullYear(), product: BRAND.name })}</span>
          <LegalLinks />
        </div>
        {/* sous 640 px seulement : au-delà, le contrôle de thème est dans l'en-tête (un seul visible à la fois) */}
        <span data-theme-slot="footer" className="inline-flex sm:hidden">
          <ThemeToggle initial={theme}
            labels={{ trigger: tc("theme"), light: tc("themeLight"), dark: tc("themeDark"), system: tc("themeSystem") }} />
        </span>
      </div>
    </footer>
  );
}
