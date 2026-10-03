import type { routing } from "./routing";
import type messages from "../../messages/fr.json";

// Clés de traduction et langues vérifiées à la compilation (useTranslations, Link, getTranslations…)
declare module "next-intl" {
  interface AppConfig {
    Locale: (typeof routing.locales)[number];
    Messages: typeof messages;
  }
}
