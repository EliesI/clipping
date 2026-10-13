export const SETTINGS_TABS = ["profile", "security", "notifications", "appearance", "accounts", "account"] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number];

/** Onglet demandé par `?onglet=` ; « profile » si la valeur est absente ou inconnue. */
export const parseTab = (v: string | string[] | undefined): SettingsTab => SETTINGS_TABS.find((t) => t === v) ?? "profile";
