"use client";
// Entrée du héros, reprise de la maquette d'un ami : le titre s'écrit lettre par lettre (les dernières lettres
// tapées laissent une traînée colorée, un curseur lumineux suit la frappe), puis il glisse à sa place et la suite
// (texte, barre de lien, liens) apparaît. Le titre complet est dans la page dès le rendu serveur (texte masqué
// visuellement : référencement et lecteurs d'écran) ; animations réduites : tout est affiché d'emblée.
import { useEffect, useState, type ReactNode } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { cn } from "@/lib/utils";

const TYPE_MS = 48;
/** Traînée derrière la lettre en cours de frappe : de la plus récente à la plus ancienne. */
const TRAIL = ["text-hero-accent-end", "text-hero-accent", "text-hero-muted"];
const EASE = [0.16, 1, 0.3, 1] as const;

export default function HeroIntro({ lead, accent, children }: { lead: string; accent: string; children: ReactNode }) {
  const reduced = !!useReducedMotion();
  const full = `${lead} ${accent}`;
  const [typed, setTyped] = useState(0);
  const [settled, setSettled] = useState(false);
  const shown = reduced ? full.length : typed;
  const done = reduced || settled;

  useEffect(() => {
    if (reduced) return;
    if (typed < full.length) {
      const id = setTimeout(() => setTyped((n) => n + 1), TYPE_MS);
      return () => clearTimeout(id);
    }
    const id = setTimeout(() => setSettled(true), 400);
    return () => clearTimeout(id);
  }, [typed, full.length, reduced]);

  return (
    <>
      <motion.h1 id="hero-title" initial={false}
        animate={done ? { y: 0, scale: 1 } : { y: 48, scale: 1.1 }} transition={{ duration: 0.9, ease: EASE }}
        className="mt-6 text-center font-heading text-[clamp(2.5rem,7vw,4.5rem)] leading-[1.08] font-bold tracking-tight">
        <span className="sr-only">{full}</span>
        <span aria-hidden="true">
          {[...full].map((ch, i) => {
            if (i >= shown) return null;
            if (i === lead.length) return <br key={i} />;   // deux lignes centrées : l'accroche, puis le mot clé
            const age = shown - 1 - i;
            const inAccent = i > lead.length;
            return (
              <span key={i} className={cn("transition-colors duration-500",
                !done && age < TRAIL.length ? TRAIL[age]
                  : inAccent ? "bg-linear-to-r from-hero-accent to-hero-accent-end bg-clip-text text-transparent" : "")}>
                {ch}
              </span>
            );
          })}
          {!done && (
            <span className="ml-1 inline-block h-[0.82em] w-[3px] translate-y-[0.08em] animate-pulse rounded-full bg-linear-to-b from-hero-accent-end to-accent shadow-[0_0_14px_var(--hero-accent-end)]" />
          )}
        </span>
      </motion.h1>
      <motion.div initial={false} animate={done ? { opacity: 1, y: 0 } : { opacity: 0, y: 16 }}
        transition={{ duration: 0.7, delay: done && !reduced ? 0.08 : 0, ease: EASE }}>
        {children}
      </motion.div>
    </>
  );
}
