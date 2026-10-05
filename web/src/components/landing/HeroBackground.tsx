"use client";
// Fond du héros : grandes taches floues aux couleurs de la marque qui dérivent lentement (immobiles si les animations
// sont réduites), fondues vers le fond de page en bas.
import { motion } from "framer-motion";

const BLOBS = [
  { className: "left-[8%] top-[6%] size-[28rem] bg-accent/35", x: [0, 60, -20, 0], y: [0, 30, 60, 0], d: 18 },
  { className: "right-[4%] top-[12%] size-[24rem] bg-accent-hover/30", x: [0, -50, 20, 0], y: [0, 50, -10, 0], d: 22 },
  { className: "left-[30%] top-[38%] size-[26rem] bg-info/40", x: [0, 40, -40, 0], y: [0, -30, 20, 0], d: 26 },
];

export default function HeroBackground() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 overflow-hidden">
      {BLOBS.map((b, i) => (
        <motion.div key={i} className={`absolute rounded-full blur-3xl ${b.className}`}
          animate={{ x: b.x, y: b.y }} transition={{ duration: b.d, repeat: Infinity, ease: "easeInOut" }} />
      ))}
      <div className="absolute inset-x-0 bottom-0 h-48 bg-linear-to-b from-transparent to-canvas" />
    </div>
  );
}
