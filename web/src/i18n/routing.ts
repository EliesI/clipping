import { defineRouting } from "next-intl/routing";

export type Locale = "fr" | "en";

export const routing = defineRouting({
  locales: ["fr", "en"],
  defaultLocale: "fr",
  localePrefix: "always",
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
  },
});
