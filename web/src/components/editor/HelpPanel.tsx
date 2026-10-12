"use client";
// Panneau « Aide » de la barre d'icônes : raccourcis clavier de l'éditeur et gestes de la souris.
import { useTranslations } from "next-intl";

type Action = "play" | "rewind" | "pause" | "faster" | "frame" | "second" | "editPoint" | "markIn" | "markOut" | "split"
  | "delete" | "marker" | "reframe" | "undo" | "redo";
type Tip = "stageSelect" | "stageMove" | "stageText" | "stageImage" | "stageZones" | "stageKeys" | "click" | "lasso" | "multi" | "rightClick"
  | "snap" | "zoom" | "drop" | "transcript" | "resize";

const SHORTCUTS: [string[], Action][] = [
  [["Espace"], "play"], [["J"], "rewind"], [["K"], "pause"], [["L"], "faster"],
  [["←", "→"], "frame"], [["Maj", "← / →"], "second"], [["↑", "↓"], "editPoint"],
  [["I"], "markIn"], [["O"], "markOut"], [["C"], "split"], [["Suppr"], "delete"], [["M"], "marker"],
  [["X"], "reframe"], [["Ctrl", "Z"], "undo"], [["Ctrl", "Y"], "redo"],
];
const GESTURES: Tip[] = ["stageSelect", "stageMove", "stageText", "stageImage", "stageZones", "stageKeys", "click", "lasso", "multi", "rightClick", "snap", "zoom", "drop", "transcript", "resize"];

export default function HelpPanel() {
  const t = useTranslations("editor.help");
  return (
    <>
      <h3>{t("keys")}</h3>
      <dl className="ed-keys">
        {SHORTCUTS.map(([keys, id]) => (
          <div key={id}>
            <dt>{keys.map((k) => <kbd key={k}>{k === "Espace" || k === "Maj" || k === "Suppr" || k === "Ctrl" ? t(`key.${k as "Espace" | "Maj" | "Suppr" | "Ctrl"}`) : k}</kbd>)}</dt>
            <dd>{t(`do.${id}`)}</dd>
          </div>
        ))}
      </dl>
      <h3>{t("mouse")}</h3>
      <ul className="ed-tips">{GESTURES.map((g) => <li key={g}>{t(`tip.${g}`)}</li>)}</ul>
    </>
  );
}
