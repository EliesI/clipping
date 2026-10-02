import type { LucideIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardAction, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";

/** Carte de chiffre (bloc shadcn dashboard-01, « section-cards ») : libellé, valeur en grand, badge d'information
 *  à droite, pied de carte discret. */
export default function StatCard({ label, value, badge, footer, icon: Icon }: {
  label: string; value: string; badge?: string; footer?: string; icon?: LucideIcon;
}) {
  return (
    <Card className="@container/card gap-4 py-5 shadow-none">
      <CardHeader className="px-5">
        <CardDescription>{label}</CardDescription>
        <CardTitle className="font-heading text-2xl font-semibold text-ink tabular-nums @[15rem]/card:text-3xl">{value}</CardTitle>
        {badge && (
          <CardAction>
            <Badge variant="outline" className="text-ink-muted">
              {Icon && <Icon aria-hidden="true" />}
              {badge}
            </Badge>
          </CardAction>
        )}
      </CardHeader>
      {footer && (
        <CardFooter className="px-5">
          <p className="line-clamp-2 text-sm text-ink-muted">{footer}</p>
        </CardFooter>
      )}
    </Card>
  );
}
