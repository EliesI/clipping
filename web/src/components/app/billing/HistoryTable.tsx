"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Entry } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Historique du registre des crédits, paginé (20 lignes par page, plus récentes d'abord). */
export default function HistoryTable({ entries, page, hasMore, onPage }: {
  entries: Entry[]; page: number; hasMore: boolean; onPage: (page: number) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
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
                  <span className="text-ink">{t(`kinds.${e.kind}`)}</span>
                  {(e.video_title || e.note) && (
                    <span className="block text-xs break-words text-ink-muted">{e.video_title ?? e.note}</span>
                  )}
                </TableCell>
                <TableCell className={cn("text-right font-medium tabular-nums", e.delta > 0 ? "text-success-ink" : "text-ink")}>
                  {e.delta > 0 ? `+${e.delta}` : e.delta}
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
