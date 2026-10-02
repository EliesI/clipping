/** Message à traduire : clé complète (« editor.save.saved ») et valeurs ICU, traduit par le composant qui l'affiche. */
export interface Msg { key: string; values?: Record<string, string | number> }

export const msg = (key: string, values?: Record<string, string | number>): Msg => (values ? { key, values } : { key });
