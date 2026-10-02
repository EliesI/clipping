import { Badge } from "@/components/ui/badge";
import type { ClipStatus } from "@/lib/backoffice";
import { cn } from "@/lib/utils";

// Une paire de tokens (fond / texte) par statut
const TONE: Record<ClipStatus, string> = {
  to_review: "bg-info text-info-ink",
  ready: "bg-success text-success-ink",
  rendering: "bg-warning text-warning-ink",
  failed: "bg-danger text-danger-ink",
};

export default function StatusBadge({ status, label }: { status: ClipStatus; label: string }) {
  return <Badge className={cn("border-transparent", TONE[status])} data-status={status}>{label}</Badge>;
}
