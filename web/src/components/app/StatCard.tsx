import type { LucideIcon } from "lucide-react";
import { Card } from "@/components/ui/card";

export default function StatCard({ label, value, hint, icon: Icon }: {
  label: string; value: string; hint?: string; icon?: LucideIcon;
}) {
  return (
    <Card className="gap-1 p-5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm text-ink-muted">{label}</p>
        {Icon && <Icon className="size-4 text-ink-faint" aria-hidden="true" />}
      </div>
      <p className="font-heading text-3xl font-bold text-ink">{value}</p>
      {hint && <p className="text-xs text-ink-faint">{hint}</p>}
    </Card>
  );
}
