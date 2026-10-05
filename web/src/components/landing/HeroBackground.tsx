"use client";
// Fond du héros, dégradé animé (inspiré du fond de la maquette d'un ami) : un dégradé conique violet, indigo et
// fuchsia qui tourne lentement, très flouté, avec des taches de lumière qui dérivent et un vignettage ; sur un noir
// violacé en thème sombre, sur du blanc (reflets plus légers) en thème clair. Fondu vers le fond de page en bas.
// Intensités reprises par le test de contraste (styles/landing-contrast.test.ts, HERO_ALPHA). Immobile si les
// animations sont réduites.
import { motion } from "framer-motion";

const BLOBS = [
  { className: "left-[-6%] top-[-8%] size-[34rem] bg-accent/12 dark:bg-accent/45", x: [0, 80, -20, 0], y: [0, 40, 80, 0], d: 20 },
  { className: "right-[-8%] top-[4%] size-[30rem] bg-brand-fuchsia/10 dark:bg-brand-fuchsia/30", x: [0, -70, 20, 0], y: [0, 60, -10, 0], d: 24 },
  { className: "left-[28%] top-[42%] size-[32rem] bg-brand-indigo/10 dark:bg-brand-indigo/35", x: [0, 50, -50, 0], y: [0, -40, 20, 0], d: 28 },
];

export default function HeroBackground() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 overflow-hidden bg-hero">
      <motion.div className="absolute top-1/2 left-1/2 size-[160vmax] -translate-x-1/2 -translate-y-1/2 opacity-15 blur-3xl dark:opacity-50"
        style={{ background: "conic-gradient(from 0deg, var(--hero), var(--accent), var(--brand-indigo), var(--hero), var(--brand-fuchsia), var(--accent), var(--hero))" }}
        animate={{ rotate: 360 }} transition={{ duration: 60, repeat: Infinity, ease: "linear" }} />
      {BLOBS.map((b, i) => (
        <motion.div key={i} className={`absolute rounded-full blur-3xl ${b.className}`}
          animate={{ x: b.x, y: b.y }} transition={{ duration: b.d, repeat: Infinity, ease: "easeInOut" }} />
      ))}
      {/* vignettage : les bords retombent dans le noir, le texte reste lisible au centre */}
      <div className="absolute inset-0" style={{ background: "radial-gradient(ellipse at 50% 35%, transparent 0%, color-mix(in srgb, var(--hero) 55%, transparent) 60%, var(--hero) 100%)" }} />
      <div className="absolute inset-x-0 bottom-0 h-20 bg-linear-to-b from-transparent to-canvas" />
    </div>
  );
}
