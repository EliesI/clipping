"use client";
import { useState } from "react";
import Link from "next/link";

export default function Home() {
  const [id, setId] = useState("");
  const valid = /^\d+$/.test(id);
  return (
    <main style={{ padding: "2rem", maxWidth: 480 }}>
      <h1>Éditeur de montage</h1>
      <p>Saisissez le numéro du clip à ouvrir.</p>
      <input value={id} onChange={(e) => setId(e.target.value.trim())} placeholder="Numéro du clip" inputMode="numeric" />
      {" "}
      {valid ? <Link href={`/clips/${id}/edit`}>Ouvrir le clip</Link> : <span>Ouvrir le clip</span>}
    </main>
  );
}
