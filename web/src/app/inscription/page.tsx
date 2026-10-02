import { redirect } from "next/navigation";
import AuthForm from "@/components/AuthForm";
import { getUser } from "@/lib/session";
import { safeNext } from "@/lib/nav";
import "@/app/auth.css";

export default async function SignupPage({ searchParams }: { searchParams: Promise<{ suite?: string }> }) {
  const suite = safeNext((await searchParams).suite);
  if (await getUser()) redirect(suite);
  return <main className="auth-page"><AuthForm mode="signup" suite={suite} /></main>;
}
