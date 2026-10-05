"use client";
// Menu des ancres de l'accueil sous 768 px (au-dessus, elles sont dans l'en-tête).
import { useState } from "react";
import { Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";

export default function MobileNav({ links, label, title, close }: {
  links: { href: string; label: string }[]; label: string; title: string; close: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="md:hidden" aria-label={label}><Menu aria-hidden="true" /></Button>
      </SheetTrigger>
      <SheetContent side="top" className="pb-6" closeLabel={close}>
        <SheetHeader><SheetTitle>{title}</SheetTitle></SheetHeader>
        <nav aria-label={title} className="flex flex-col gap-1 px-4">
          {links.map((l) => (
            <a key={l.href} href={l.href} onClick={() => setOpen(false)}
              className="flex min-h-11 items-center rounded-md px-3 text-base font-medium hover:bg-surface-raised">{l.label}</a>
          ))}
        </nav>
      </SheetContent>
    </Sheet>
  );
}
