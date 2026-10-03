import type { MetadataRoute } from "next";

export const dynamic = "force-dynamic";   // CF_ENV lu au démarrage du conteneur, pas à la construction de l'image

export default function robots(): MetadataRoute.Robots {
  return process.env.CF_ENV === "prod"
    ? { rules: { userAgent: "*", allow: "/", disallow: ["/fr/app", "/en/app", "/backend/"] } }
    : { rules: { userAgent: "*", disallow: "/" } };
}
