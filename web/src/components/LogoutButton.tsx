"use client";
import { BACKEND } from "@/lib/api";

export default function LogoutButton() {
  return (
    <button type="button" className="logout" onClick={async () => {
      await fetch(`${BACKEND}/auth/logout`, { method: "POST" }).catch(() => undefined);
      location.assign("/");
    }}>Se déconnecter</button>
  );
}
