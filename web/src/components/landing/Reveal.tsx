"use client";
// Apparition douce (fondu et léger glissé) à l'arrivée dans l'écran ; le contenu est dans la page dès le rendu
// serveur (référencement, lecteurs d'écran).
import { motion } from "framer-motion";
import type { ReactNode } from "react";

export default function Reveal({ children, delay = 0, className, as = "div" }: {
  children: ReactNode; delay?: number; className?: string; as?: "div" | "li" | "h1" | "p";
}) {
  const Tag = motion[as];
  return (
    <Tag className={className} initial={{ opacity: 0, y: 24 }} whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-60px" }} transition={{ duration: 0.7, delay, ease: [0.16, 1, 0.3, 1] }}>
      {children}
    </Tag>
  );
}
