import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import AuthScreen, { type AuthPageProps } from "../AuthScreen";

export async function generateMetadata({ params }: AuthPageProps): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as "fr" | "en", namespace: "auth" });
  return { title: t("signupTitle") };
}

export default function SignupPage(props: AuthPageProps) {
  return <AuthScreen mode="signup" {...props} />;
}
