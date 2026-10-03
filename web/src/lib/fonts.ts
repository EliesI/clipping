import localFont from "next/font/local";

export const inter = localFont({ src: "../fonts/inter-latin-wght-normal.woff2", variable: "--font-inter", display: "swap" });
export const spaceGrotesk = localFont({ src: "../fonts/space-grotesk-latin-wght-normal.woff2", variable: "--font-space-grotesk", display: "swap" });
/** Mot-logo (Logo) uniquement. */
export const unbounded = localFont({ src: "../fonts/unbounded-latin-wght-normal.woff2", variable: "--font-unbounded", display: "swap" });

/** Variables de police à poser sur <html>. */
export const FONT_VARIABLES = `${inter.variable} ${spaceGrotesk.variable} ${unbounded.variable}`;
