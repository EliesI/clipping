import Link from "next/link";
import LogoutButton from "@/components/LogoutButton";
import { getLanding, requireUser } from "@/lib/session";
import "./backoffice.css";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const [user, landing] = await Promise.all([requireUser("/app"), getLanding()]);
  return (
    <div className="bo">
      <header className="bo-bar">
        <Link href="/app" className="bo-logo">{landing.product_name}</Link>
        <nav><Link href="/app">Mes clips</Link></nav>
        <span className="bo-user">{user.email}</span>
        <LogoutButton />
      </header>
      <main className="bo-main">{children}</main>
    </div>
  );
}
