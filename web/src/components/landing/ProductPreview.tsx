import { useTranslations } from "next-intl";
import { Film } from "lucide-react";
import DemoClip from "@/components/app/DemoClip";
import type { Landing } from "@/lib/session";

const SLOTS = 3;

/** Aperçu produit : les clips de démo en 9:16 dans un cadre de fenêtre sobre. Sans clips (API muette), des
 *  emplacements neutres gardent la mise en page. Sous 768 px, la rangée défile horizontalement. */
export default function ProductPreview({ demo }: { demo: Landing["demo"] }) {
  const t = useTranslations("landing.preview");
  const clips = demo.slice(0, SLOTS);
  return (
    <figure id="demo" aria-label={t("label")} className="mx-auto mt-14 max-w-4xl md:mt-16">
      <div className="rounded-lg border border-border bg-surface p-2 shadow-soft md:p-3">
        <div aria-hidden="true" className="flex items-center gap-1.5 px-2 pt-1 pb-3">
          <span className="size-2.5 rounded-full bg-border-strong/50" />
          <span className="size-2.5 rounded-full bg-border-strong/50" />
          <span className="size-2.5 rounded-full bg-border-strong/50" />
        </div>
        <div data-scroll-x
          className="flex snap-x snap-mandatory gap-3 overflow-x-auto rounded-md bg-surface-raised p-3 md:gap-6 md:p-8">
          {clips.length > 0
            ? clips.map((c) => (
                <DemoClip key={c.id} id={c.id} title={c.title} className="w-[min(13rem,62vw)] md:w-56" />
              ))
            : Array.from({ length: SLOTS }, (_, i) => (
                <div key={i} role="img" aria-label={t("placeholder")}
                  className="grid aspect-[9/16] w-[min(13rem,62vw)] shrink-0 snap-center place-items-center rounded-lg border border-border bg-surface first:ml-auto last:mr-auto md:w-56">
                  <Film aria-hidden="true" className="size-8 text-ink-faint" />
                </div>
              ))}
        </div>
      </div>
      <figcaption className="mt-4 text-center text-sm text-ink-faint">{t("caption")}</figcaption>
    </figure>
  );
}
