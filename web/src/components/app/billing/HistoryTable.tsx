"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { type Entry, hoursLabel } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Historique des soldes (clips et minutes d'analyse), paginé (20 lignes par page, plus récentes d'abord) ; chaque
 *  quantité porte son unité : « −1 clip », « −2 h 05 d'analyse ». */
export default function HistoryTable({ entries, page, hasMore, onPage }: {
  entries: Entry[]; page: number; hasMore: boolean; onPage: (page: number) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const amount = (e: Entry) => {
    const sign = e.delta > 0 ? "+" : e.delta < 0 ? "−" : "";
    const n = Math.abs(e.delta);
    return sign + (e.unit === "minutes" ? t("deltaMinutes", { hours: hoursLabel(n) }) : t("deltaClips", { count: n }));
  };
  // débit : clips créés ou analyse d'une rediff selon l'unité
  const kind = (e: Entry) => (e.unit === "minutes" && (e.kind === "reserve" || e.kind === "usage_unlimited")
    ? t(`kinds.${e.kind}_minutes`) : t(`kinds.${e.kind}`));
  if (entries.length === 0) return <p className="text-sm text-ink-muted">{t("historyEmpty")}</p>;
  return (
    <div className="flex flex-col gap-3">
      <div data-scroll-x className="max-w-full overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("colDate")}</TableHead>
              <TableHead>{t("colLabel")}</TableHead>
              <TableHead className="text-right">{t("colDelta")}</TableHead>
              <TableHead>{t("colPool")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {entries.map((e) => (
              <TableRow key={e.id}>
                <TableCell className="whitespace-nowrap text-ink-muted">
                  {format.dateTime(new Date(e.created_at), { dateStyle: "medium" })}
                </TableCell>
                <TableCell className="min-w-48">
                  <span className="text-ink">{kind(e)}</span>
                  {(e.video_title || e.note) && (
                    <span className="block text-xs break-words text-ink-muted">{e.video_title ?? e.note}</span>
                  )}
                </TableCell>
                <TableCell className={cn("text-right font-medium whitespace-nowrap tabular-nums", e.delta > 0 ? "text-success-ink" : "text-ink")}>
                  {amount(e)}
                </TableCell>
                <TableCell className="text-ink-muted">{t(`pools.${e.pool}`)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {(page > 1 || hasMore) && (
        <nav aria-label={t("pageLabel")} className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>{t("prev")}</Button>
          <Button variant="outline" size="sm" disabled={!hasMore} onClick={() => onPage(page + 1)}>{t("next")}</Button>
        </nav>
      )}
    </div>
  );
}
