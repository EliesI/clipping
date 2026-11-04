import { defineRouting } from "next-intl/routing";

export type Locale = "fr" | "en";

export const routing = defineRouting({
  locales: ["fr", "en"],
  defaultLocale: "fr",
  localePrefix: "always",
  // cookie d'un an (comme celui posé à la connexion) : par défaut next-intl en fait un cookie de session, qui
  // écraserait le premier et ferait oublier la langue à la fermeture du navigateur
  localeCookie: { maxAge: 60 * 60 * 24 * 365 },
  pathnames: {
    "/": "/",
    "/connexion": { fr: "/connexion", en: "/login" },
    "/inscription": { fr: "/inscription", en: "/signup" },
    "/mentions-legales": { fr: "/mentions-legales", en: "/legal-notice" },
    "/cgv": { fr: "/cgv", en: "/terms" },
    "/confidentialite": { fr: "/confidentialite", en: "/privacy" },
    "/mot-de-passe-oublie": { fr: "/mot-de-passe-oublie", en: "/forgot-password" },
    "/nouveau-mot-de-passe": { fr: "/nouveau-mot-de-passe", en: "/reset-password" },
    "/confirmer-email": { fr: "/confirmer-email", en: "/confirm-email" },
    "/accepter-conditions": { fr: "/accepter-conditions", en: "/accept-terms" },
    "/legende/[token]": { fr: "/legende/[token]", en: "/caption/[token]" },
    "/app": "/app",
    "/app/clips": "/app/clips",
    "/app/clips/[id]": "/app/clips/[id]",
    "/app/clips/[id]/edit": "/app/clips/[id]/edit",
    "/app/videos/[id]/moments": "/app/videos/[id]/moments",
    "/app/settings": "/app/settings",
    "/app/subscription": { fr: "/app/abonnement", en: "/app/subscription" },
    "/app/help": "/app/help",
    "/app/changelog": "/app/changelog",
    "/app/affiliation": "/app/affiliation",
    "/app/billing/success": "/app/billing/success",
  },
});
