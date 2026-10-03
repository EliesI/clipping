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
    "/app": "/app",
    "/app/clips": "/app/clips",
    "/app/clips/[id]": "/app/clips/[id]",
    "/app/clips/[id]/edit": "/app/clips/[id]/edit",
    "/app/settings": "/app/settings",
    "/app/help": "/app/help",
    "/app/billing/success": "/app/billing/success",
  },
});
