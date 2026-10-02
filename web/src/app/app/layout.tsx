import Link from "next/link";
import LogoutButton from "@/components/LogoutButton";
import { getLanding, getUser } from "@/lib/session";
import "./backoffice.css";

// La mise en page n'impose pas la connexion : chaque page appelle requireUser(<son chemin>), ce qui garde le lien
// profond dans la redirection (une redirection ici l'emporterait toujours avec « /app »).
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const [user, landing] = await Promise.all([getUser(), getLanding()]);
  return (
    <div className="bo">
      <header className="bo-bar">
        <Link href="/app" className="bo-logo">{landing.product_name}</Link>
        {user && (
          <>
            <nav><Link href="/app">Mes clips</Link></nav>
            <span className="bo-user">{user.email}</span>
            <LogoutButton />
          </>
        )}
      </header>
      <main className="bo-main">{children}</main>
    </div>
  );
}
