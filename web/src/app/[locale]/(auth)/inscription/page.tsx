import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import type { Locale } from "@/i18n/routing";
import { getTranslations } from "next-intl/server";
import AuthScreen, { type AuthPageProps } from "../AuthScreen";

export async function generateMetadata({ params }: AuthPageProps): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "auth" });
  return socialMeta(locale, "/inscription", { title: t("signupTitle") });
}

export default function SignupPage(props: AuthPageProps) {
  return <AuthScreen mode="signup" {...props} />;
}
