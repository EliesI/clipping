import * as React from "react"

/** Seuil de shadcn : sous 768 px, la barre latérale devient un tiroir. */
export const MOBILE_BREAKPOINT = 768

function subscribe(onChange: () => void) {
  const mql = window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`)
  mql.addEventListener("change", onChange)
  return () => mql.removeEventListener("change", onChange)
}

/** Version useSyncExternalStore du hook de shadcn (même seuil ; faux au rendu serveur). */
export function useIsMobile() {
  return React.useSyncExternalStore(subscribe, () => window.innerWidth < MOBILE_BREAKPOINT, () => false)
}
