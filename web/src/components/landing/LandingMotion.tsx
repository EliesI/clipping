"use client";
// Animations de l'accueil : framer-motion suit le réglage « réduire les animations » du système.
import { MotionConfig } from "framer-motion";
import type { ReactNode } from "react";

export default function LandingMotion({ children }: { children: ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}
