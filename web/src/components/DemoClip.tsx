"use client";
import { useEffect, useRef, useState } from "react";
import { BACKEND } from "@/lib/api";

export default function DemoClip({ id, title }: { id: number; title: string }) {
  const [muted, setMuted] = useState(true);
  const ref = useRef<HTMLVideoElement>(null);
  // React ne reflète pas toujours `muted` sur l'élément : on l'applique à la main.
  useEffect(() => { if (ref.current) ref.current.muted = muted; }, [muted]);
  return (
    <figure className="demo-clip">
      <video ref={ref} aria-label={title} src={`${BACKEND}/landing/clips/${id}/video`} muted={muted} autoPlay loop
        playsInline preload="metadata" />
      <button type="button" className="demo-sound" onClick={() => setMuted((m) => !m)}>
        {muted ? "Activer le son" : "Couper le son"}
      </button>
    </figure>
  );
}
