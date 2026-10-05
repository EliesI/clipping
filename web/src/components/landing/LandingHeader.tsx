import { useTranslations } from "next-intl";
import Logo from "@/components/app/Logo";
import ThemeToggle from "@/components/app/ThemeToggle";
import { Button } from "@/components/ui/button";
import { BRAND } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import type { ThemeChoice } from "@/lib/theme";
import MobileNav from "./MobileNav";

export const ANCHORS = ["features", "pricing", "faq"] as const;

/** En-tête fin et collant : mot-logo, ancres de la page (≥ 768 px), thème, connexion et inscription. */
export default function LandingHeader({ signedIn, theme }: { signedIn: boolean; theme: ThemeChoice }) {
  const t = useTranslations("landing");
  const tc = useTranslations("common");
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-canvas/85 backdrop-blur supports-[backdrop-filter]:bg-canvas/70">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-3 px-4 md:px-6">
        <div className="flex items-center gap-6">
          <Link href="/" aria-label={BRAND.name}
            className="inline-flex min-h-10 items-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-focus">
            <span className="sm:hidden"><Logo compact /></span>
            <span className="hidden sm:inline-flex"><Logo /></span>
          </Link>
          <nav aria-label={t("navLabel")} className="hidden items-center gap-1 md:flex">
            {ANCHORS.map((a) => (
              <Button key={a} asChild variant="ghost" size="sm" className="text-sm text-ink-muted hover:text-ink">
                <a href={`#${a}`}>{t(`nav.${a}`)}</a>
              </Button>
            ))}
          </nav>
        </div>
        <div className="flex items-center gap-1 sm:gap-2">
          <MobileNav label={t("menu")} title={t("navLabel")} close={t("menuClose")}
            links={[{ href: "#how", label: t("nav.how") }, ...ANCHORS.map((a) => ({ href: `#${a}`, label: t(`nav.${a}`) }))]} />
          <span data-theme-slot="header" className="hidden sm:inline-flex">
            <ThemeToggle initial={theme}
              labels={{ trigger: tc("theme"), light: tc("themeLight"), dark: tc("themeDark"), system: tc("themeSystem") }} />
          </span>
          {signedIn ? (
            <Button asChild><Link href="/app">{t("myClips")}</Link></Button>
          ) : (
            <>
              <Button asChild variant="ghost" className="px-2 whitespace-nowrap min-[360px]:px-3 sm:px-4"><Link href="/connexion">{t("login")}</Link></Button>
              <Button asChild className="px-3 whitespace-nowrap min-[360px]:px-4 sm:px-5"><Link href="/inscription">{t("signup")}</Link></Button>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
