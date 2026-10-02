import { Play } from "lucide-react";
import Logo from "./Logo";

/** Colonne visuelle des pages d'auth (dès 768 px) : dégradé violet de la marque, mot-logo, vignette 9:16 d'exemple
 *  dessinée en CSS (sous-titre façon clip court) et accroche. Purement décoratif : masqué aux lecteurs d'écran. */
export default function AuthVisual({ tagline, caption }: { tagline: string; caption: string }) {
  return (
    <div aria-hidden="true" data-testid="auth-visual"
      className="relative hidden flex-col items-center justify-center gap-6 overflow-hidden bg-linear-to-br from-accent to-accent-hover p-10 text-white md:flex">
      <span className="pointer-events-none absolute -top-24 -right-24 size-72 rounded-full bg-white/10 blur-2xl" />
      <span className="pointer-events-none absolute -bottom-28 -left-24 size-80 rounded-full bg-white/10 blur-3xl" />
      <Logo className="relative text-4xl text-white" />
      <div className="relative flex aspect-[9/16] w-32 flex-col justify-between rounded-2xl border border-white/25 bg-white/10 p-2.5 shadow-overlay lg:w-36">
        <span className="self-end rounded-full bg-white/20 px-1.5 py-0.5 text-[10px] font-medium tabular-nums">0:32</span>
        <span className="flex size-10 items-center justify-center self-center rounded-full bg-white/25">
          <Play className="size-4 translate-x-px fill-current" />
        </span>
        <span className="flex flex-col items-center gap-1.5">
          <span className="rounded-sm bg-white px-1.5 py-0.5 text-center text-[10px] leading-tight font-extrabold text-accent uppercase">
            {caption}
          </span>
          <span className="h-1 w-full overflow-hidden rounded-full bg-white/25"><span className="block h-full w-2/5 rounded-full bg-white" /></span>
        </span>
      </div>
      <p className="relative max-w-xs text-center font-heading text-lg font-semibold text-balance">{tagline}</p>
    </div>
  );
}
