// Vignette schématique d'une mise en page (format 9:16) : où vont la personne, les deux panneaux, le jeu.
import type { Layout } from "@/lib/types";

const HEAD = "currentColor";

export default function LayoutIcon({ layout, className }: { layout: Layout | "auto" | "CAM"; className?: string }) {
  const person = (cx: number, cy: number, r: number) => (
    <g fill={HEAD}>
      <circle cx={cx} cy={cy} r={r} />
      <path d={`M${cx - r * 1.9} ${cy + r * 3.4} Q${cx} ${cy + r * 0.9} ${cx + r * 1.9} ${cy + r * 3.4} Z`} />
    </g>
  );
  let body: React.ReactNode;
  switch (layout) {
    case "S0": case "S1": body = person(layout === "S0" ? 10 : 14, 13, 4); break;
    case "DUO": body = <>{person(7.5, 15, 3)}{person(16.5, 15, 3)}</>; break;
    case "STACK": body = <>
      {person(12, 6.5, 2.4)}{person(12, 22.5, 2.4)}
      <line x1="1" y1="16" x2="23" y2="16" stroke={HEAD} strokeWidth="1" />
    </>; break;
    case "FIT": body = <rect x="2" y="11" width="20" height="10" rx="1" fill={HEAD} opacity="0.85" />; break;
    case "GAME": body = <>
      <rect x="1" y="1" width="22" height="30" rx="2" fill={HEAD} opacity="0.2" />
      <rect x="1" y="9" width="22" height="13" fill={HEAD} opacity="0.85" />
    </>; break;
    case "CAM": body = <>
      <rect x="1" y="1" width="22" height="10" fill={HEAD} opacity="0.35" />{person(12, 4.5, 2)}
      <rect x="1" y="11" width="22" height="20" fill={HEAD} opacity="0.85" />
    </>; break;
    default: body = <path d="M12 9l1.6 4.4L18 15l-4.4 1.6L12 21l-1.6-4.4L6 15l4.4-1.6z" fill={HEAD} />;   // automatique
  }
  return (
    <svg viewBox="0 0 24 32" className={className} aria-hidden="true">
      <rect x="0.5" y="0.5" width="23" height="31" rx="2.5" fill="none" stroke="currentColor" strokeOpacity="0.5" />
      {body}
    </svg>
  );
}
