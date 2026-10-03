import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";
import { getTranslations } from "next-intl/server";
import { BRAND } from "@/config/brand";
import type { Locale } from "@/i18n/routing";

export const OG_SIZE = { width: 1200, height: 630 };

/** Aperçu 1200×630 : logo, slogan et trois cadres 9:16 (clips). Polices : Unbounded 800 (logo) et Inter 700 (slogan), en TTF dans src/fonts car
 *  l'API d'image ne lit pas le woff2 (instances statiques tirées des polices variables du site). */
export async function ogImage(locale: Locale) {
  const dir = join(process.cwd(), "src/fonts");
  const [logoFont, textFont, t] = await Promise.all([readFile(join(dir, "unbounded-800-logo.ttf")), readFile(join(dir, "inter-700-og.ttf")),
    getTranslations({ locale, namespace: "seo" })]);
  const phone = (rotate: number, top: number, hue: string) => (
    <div style={{
      display: "flex", flexDirection: "column", justifyContent: "flex-end", width: 160, height: 284, marginLeft: -34,
      marginTop: top, borderRadius: 28, border: "3px solid rgba(255,255,255,0.18)", padding: 16,
      background: `linear-gradient(160deg, ${hue}, #15121f)`, transform: `rotate(${rotate}deg)`,
    }}>
      <div style={{ display: "flex", background: "#fff", borderRadius: 8, height: 14, width: "80%" }} />
      <div style={{ display: "flex", background: "#7C3AED", borderRadius: 8, height: 14, width: "55%", marginTop: 8 }} />
    </div>
  );
  return new ImageResponse(
    (
      <div style={{
        display: "flex", width: "100%", height: "100%", padding: "72px 70px", alignItems: "center",
        background: "radial-gradient(circle at 85% 20%, rgba(124,58,237,0.35), #0B0B10 60%)", color: "#fff",
      }}>
        <div style={{ display: "flex", flexDirection: "column", flex: 1 }}>
          <div style={{ display: "flex", fontFamily: "Unbounded", fontWeight: 800, fontSize: 120, color: "#7C3AED", letterSpacing: -3 }}>
            {BRAND.name}
          </div>
          <div style={{ display: "flex", fontFamily: "Inter", fontSize: 50, fontWeight: 700, lineHeight: 1.2, marginTop: 36, maxWidth: 520 }}>
            {t("slogan")}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center" }}>
          {phone(-6, 40, "#4c1d95")}{phone(0, -30, "#7C3AED")}{phone(6, 40, "#312e81")}
        </div>
      </div>
    ),
    { ...OG_SIZE, fonts: [
      { name: "Unbounded", data: logoFont, style: "normal", weight: 800 },
      { name: "Inter", data: textFont, style: "normal", weight: 700 },
    ] },
  );
}
