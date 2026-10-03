type Rgba = { r: number; g: number; b: number; a: number };

export function parseColor(color: string): Rgba {
  const c = color.trim();
  const hex = /^#([0-9a-f]{6})$/i.exec(c);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255, a: 1 };
  }
  const m = /^rgba?\(\s*(\d+)\s*[,\s]\s*(\d+)\s*[,\s]\s*(\d+)\s*(?:[,/]\s*([\d.]+)\s*)?\)$/i.exec(c);
  if (m) return { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] };
  throw new Error(`Couleur non reconnue : ${color}`);
}

/** Compose une couleur (éventuellement translucide) sur un fond opaque. */
function flatten(fg: Rgba, under: Rgba): Rgba {
  const mix = (f: number, u: number) => f * fg.a + u * (1 - fg.a);
  return { r: mix(fg.r, under.r), g: mix(fg.g, under.g), b: mix(fg.b, under.b), a: 1 };
}

function luminance({ r, g, b }: Rgba): number {
  const lin = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

/** Rapport de contraste WCAG 2.1. Une couleur rgba est composée sur `under` (blanc par défaut). */
export function contrastRatio(fg: string, bg: string, under = "#FFFFFF"): number {
  const base = parseColor(under);
  const back = flatten(parseColor(bg), base);
  const front = flatten(parseColor(fg), back);
  const l1 = luminance(front);
  const l2 = luminance(back);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
