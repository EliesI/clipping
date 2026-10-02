import { useSyncExternalStore } from "react";

const noop = () => () => {};
/** false au rendu serveur et avant l'hydratation, true ensuite (boutons désactivés jusque-là). */
export const useHydrated = () => useSyncExternalStore(noop, () => true, () => false);
