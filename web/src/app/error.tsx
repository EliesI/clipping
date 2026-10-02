"use client";
// Frontière d'erreur du segment racine : elle capte aussi les erreurs levées par app/app/layout.tsx.
export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <div style={{ display: "grid", placeItems: "center", gap: 12, minHeight: "60vh", padding: 16, textAlign: "center", color: "#9a9aa6", background: "#0b0b0f" }}>
      <p>Service indisponible, réessaie dans un instant.</p>
      <button type="button" onClick={reset}
        style={{ background: "none", border: "1px solid #33333d", color: "#f5f5f7", borderRadius: 8, padding: "8px 14px", cursor: "pointer" }}>
        Réessayer
      </button>
    </div>
  );
}
