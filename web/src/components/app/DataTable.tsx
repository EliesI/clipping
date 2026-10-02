"use client";
import { useMemo, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export interface Column<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number;
}

type Direction = "ascending" | "descending";

export default function DataTable<T>({ columns, rows, rowKey, caption, renderCard }: {
  columns: Column<T>[]; rows: T[]; rowKey: (row: T) => string | number; caption: string;
  /** Sous 768 px : contenu de la carte d'une ligne (par défaut, libellé / valeur de chaque colonne). */
  renderCard?: (row: T) => ReactNode;
}) {
  const [sort, setSort] = useState<{ key: string; dir: Direction } | null>(null);

  const sorted = useMemo(() => {
    const col = columns.find((c) => c.key === sort?.key);
    if (!sort || !col?.sortValue) return rows;
    const value = col.sortValue;
    const factor = sort.dir === "ascending" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const x = value(a), y = value(b);
      const cmp = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return cmp * factor;
    });
  }, [columns, rows, sort]);

  const toggle = (key: string) =>
    setSort((s) => (s?.key === key && s.dir === "ascending" ? { key, dir: "descending" } : { key, dir: "ascending" }));

  return (
    <>
      <Table className="hidden md:table">
        <TableCaption className="sr-only">{caption}</TableCaption>
        <TableHeader>
          <TableRow>
            {columns.map((c) => {
              const active = sort?.key === c.key ? sort.dir : undefined;
              const Icon = active === "ascending" ? ArrowUp : active === "descending" ? ArrowDown : ArrowUpDown;
              return (
                <TableHead key={c.key} aria-sort={c.sortValue ? (active ?? "none") : undefined}>
                  {c.sortValue ? (
                    <button type="button" onClick={() => toggle(c.key)} className="inline-flex min-h-10 items-center gap-1 rounded-sm font-medium text-ink hover:text-accent-ink">
                      {c.header}
                      <Icon className="size-3.5" aria-hidden="true" />
                    </button>
                  ) : c.header}
                </TableHead>
              );
            })}
          </TableRow>
        </TableHeader>
        <TableBody>
          {sorted.map((row) => (
            <TableRow key={rowKey(row)}>
              {columns.map((c) => <TableCell key={c.key}>{c.cell(row)}</TableCell>)}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {/* Sous 768 px : une carte par ligne, libellé / valeur en liste de définitions (ou carte fournie) */}
      <ul className="flex flex-col gap-3 md:hidden" aria-label={caption}>
        {renderCard ? sorted.map((row) => <li key={rowKey(row)}>{renderCard(row)}</li>) : sorted.map((row) => (
          <li key={rowKey(row)} className="rounded-lg border border-border bg-surface p-4">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
              {columns.map((c) => (
                <div key={c.key} className="contents">
                  <dt className="text-ink-muted">{c.header}</dt>
                  <dd className="min-w-0 break-words text-ink">{c.cell(row)}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
    </>
  );
}
