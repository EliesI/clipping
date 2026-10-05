"use client";
// Choix du modèle en cartes : nom lisible, description, et aperçu en direct du clip au survol ou au focus
// (`onHover`) ; le clic applique (`onPick`).
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

const KNOWN = new Set(["classic", "minimal", "gaming"]);

interface Props {
  templates: Record<string, Record<string, unknown>>; current: string;
  onHover: (name: string | null) => void; onPick: (name: string) => void; disabled?: boolean;
}

export default function TemplateCards({ templates, current, onHover, onPick, disabled }: Props) {
  const t = useTranslations("editor.templates");
  return (
    <div role="radiogroup" aria-label={t("label")} className="ed-templates" onMouseLeave={() => onHover(null)}>
      {Object.entries(templates).map(([name, conf]) => {
        const known = KNOWN.has(name);
        return (
          <button key={name} type="button" role="radio" aria-checked={name === current} disabled={disabled}
                  className={cn("ed-template", name === current && "is-current")}
                  onMouseEnter={() => onHover(name)} onMouseLeave={() => onHover(null)}
                  onFocus={() => onHover(name)} onBlur={() => onHover(null)} onClick={() => onPick(name)}>
            <span className="ed-template-name">{known ? t(`${name}.label` as "classic.label") : name}</span>
            {known && <span className="ed-template-desc">{t(`${name}.description` as "classic.description")}</span>}
            {conf.layout === "camsplit" && <span className="ed-template-tag">{t("camsplitTag")}</span>}
          </button>
        );
      })}
    </div>
  );
}
