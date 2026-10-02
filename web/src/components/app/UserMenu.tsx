"use client";
import { useLocale, useTranslations } from "next-intl";
import { LogOut, Settings } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Link } from "@/i18n/navigation";
import { BACKEND, navigation } from "@/lib/api";

/** « jean.dupont@ex.fr » → « JD » ; « elies@ex.fr » → « EL ». */
export function initials(email: string): string {
  const local = email.split("@")[0] ?? "";
  const parts = local.split(/[._+-]+/).filter(Boolean);
  const s = parts.length >= 2 ? parts[0][0] + parts[1][0] : local.slice(0, 2);
  return s.toUpperCase();
}

export default function UserMenu({ email }: { email: string }) {
  const t = useTranslations("nav");
  const locale = useLocale();
  async function logout() {
    await fetch(`${BACKEND}/auth/logout`, { method: "POST" }).catch(() => undefined);
    navigation.go(`/${locale}`);
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={t("account")} className="rounded-full">
          <Avatar>
            <AvatarFallback className="bg-accent-soft text-xs font-semibold text-accent-ink">{initials(email)}</AvatarFallback>
          </Avatar>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64 max-w-[calc(100vw-2rem)]">
        <DropdownMenuLabel className="font-normal">
          <span className="block truncate text-sm text-ink" title={email}>{email}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild className="min-h-10">
          <Link href="/app/settings"><Settings aria-hidden="true" />{t("settings")}</Link>
        </DropdownMenuItem>
        <DropdownMenuItem className="min-h-10" onSelect={() => { void logout(); }}>
          <LogOut aria-hidden="true" />{t("logout")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
