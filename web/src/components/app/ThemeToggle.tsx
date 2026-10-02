"use client";
import { useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { applyTheme, type ThemeChoice } from "@/lib/theme";

interface Props {
  labels: { light: string; dark: string; system: string; trigger: string };
  initial: ThemeChoice;
}

export default function ThemeToggle({ labels, initial }: Props) {
  const [choice, setChoice] = useState<ThemeChoice>(initial);
  const Icon = choice === "dark" ? Moon : choice === "light" ? Sun : Monitor;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={labels.trigger}>
          <Icon aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuRadioGroup value={choice} onValueChange={(v) => { const c = v as ThemeChoice; setChoice(c); applyTheme(c); }}>
          <DropdownMenuRadioItem value="light">{labels.light}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark">{labels.dark}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system">{labels.system}</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
