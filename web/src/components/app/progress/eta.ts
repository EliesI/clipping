/** Temps restant arrondi à la minute supérieure ; null sous une minute. */
export const etaMinutes = (s: number) => (s < 60 ? null : Math.ceil(s / 60));
