"use client";
import { useState } from "react";
import Link from "next/link";
import { BACKEND } from "@/lib/api";

const MESSAGES: Record<number, string> = {
  409: "Cet e-mail est déjà utilisé",
  401: "E-mail ou mot de passe incorrect",
  429: "Trop de tentatives, réessaie dans quelques minutes",
};
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export default function AuthForm({ mode, suite, onDone = (url) => location.assign(url) }: {
  mode: "signup" | "login"; suite: string; onDone?: (url: string) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const clean = email.trim().toLowerCase();
    if (!EMAIL.test(clean)) return setError("E-mail invalide");
    if (password.length < 8) return setError("Mot de passe trop court (8 caractères minimum)");
    if (password.length > 128) return setError("Mot de passe trop long (128 caractères maximum)");
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`${BACKEND}/auth/${signup ? "signup" : "login"}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: clean, password }),
      });
      if (r.ok) return onDone(suite);
      setError(MESSAGES[r.status] ?? "Erreur, réessaie dans un instant");
    } catch {
      setError("Service injoignable, réessaie dans un instant");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="auth-card" onSubmit={submit} noValidate>
      <h1>{signup ? "Créer un compte" : "Connexion"}</h1>
      <label>E-mail<input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Mot de passe<input type="password" autoComplete={signup ? "new-password" : "current-password"}
        value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      {error && <p role="alert" className="auth-error">{error}</p>}
      <button type="submit" disabled={busy}>{signup ? "Créer mon compte" : "Se connecter"}</button>
      <p className="auth-switch">
        {signup ? <>Déjà un compte ? <Link href={`/connexion?suite=${encodeURIComponent(suite)}`}>Se connecter</Link></>
                : <>Pas encore de compte ? <Link href={`/inscription?suite=${encodeURIComponent(suite)}`}>Créer un compte</Link></>}
      </p>
    </form>
  );
}
