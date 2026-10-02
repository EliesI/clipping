import type { Landing } from "@/lib/session";
import type { ThemeChoice } from "@/lib/theme";
import Faq from "./Faq";
import Features from "./Features";
import FinalCta from "./FinalCta";
import Hero from "./Hero";
import HowItWorks from "./HowItWorks";
import LandingFooter from "./LandingFooter";
import LandingHeader from "./LandingHeader";
import Pricing from "./Pricing";

/** Page d'accueil publique, sans accès réseau : la page serveur lui fournit les données. */
export default function LandingPage({ landing, signedIn, theme }: {
  landing: Landing; signedIn: boolean; theme: ThemeChoice;
}) {
  return (
    <div className="min-h-dvh bg-canvas text-ink">
      <LandingHeader signedIn={signedIn} theme={theme} />
      <main>
        <Hero signedIn={signedIn} demo={landing.demo} />
        <HowItWorks />
        <Features />
        <Pricing plans={landing.plans} signedIn={signedIn} />
        <Faq />
        <FinalCta signedIn={signedIn} />
      </main>
      <LandingFooter signedIn={signedIn} theme={theme} />
    </div>
  );
}
