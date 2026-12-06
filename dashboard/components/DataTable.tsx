"use client";
import { useState } from "react";
import {
  ColumnDef, SortingState, flexRender, getCoreRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight } from "lucide-react";
import { Empty } from "./ui";
import type { J } from "@/lib/api";

type Props = {
  columns: ColumnDef<J, J>[];
  data: J[];
  pageSize?: number; // client pagination when set
  manualSort?: { sorting: SortingState; onSortingChange: (s: SortingState) => void }; // server sort
  onRowClick?: (row: J) => void;
  emptyTitle?: string;
  emptyBody?: string;
};

export function DataTable({ columns, data, pageSize, manualSort, onRowClick, emptyTitle = "Nothing here", emptyBody }: Props) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const table = useReactTable({
    columns, data,
    state: { sorting: manualSort ? manualSort.sorting : sorting },
    onSortingChange: (u) => {
      const cur = manualSort ? manualSort.sorting : sorting;
      const next = typeof u === "function" ? u(cur) : u;
      if (manualSort) manualSort.onSortingChange(next);
      else setSorting(next);
    },
    manualSorting: !!manualSort,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: manualSort ? undefined : getSortedRowModel(),
    getPaginationRowModel: pageSize ? getPaginationRowModel() : undefined,
    initialState: pageSize ? { pagination: { pageSize } } : undefined,
    enableSortingRemoval: false,
  });
  if (!data.length) return <Empty title={emptyTitle} body={emptyBody} />;
  return (
    <div>
      <div className="scroll-thin overflow-x-auto">
        <table className="tbl w-full text-[13px]">
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sorted = h.column.getIsSorted();
                  return (
                    <th key={h.id} onClick={h.column.getToggleSortingHandler()}
                      className={h.column.getCanSort() ? "cursor-pointer select-none hover:!text-fg" : ""}>
                      <span className="inline-flex items-center gap-1">
                        {flexRender(h.column.columnDef.header, h.getContext())}
                        {sorted === "asc" && <ArrowUp size={11} className="text-fg" />}
                        {sorted === "desc" && <ArrowDown size={11} className="text-fg" />}
                      </span>
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr key={r.id} onClick={onRowClick ? () => onRowClick(r.original) : undefined}
                className={onRowClick ? "cursor-pointer" : ""}>
                {r.getVisibleCells().map((c) => (
                  <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pageSize && table.getPageCount() > 1 && (
        <div className="mt-3 flex items-center justify-between text-xs text-mute">
          <span className="num">Page {table.getState().pagination.pageIndex + 1} / {table.getPageCount()} - {data.length} rows</span>
          <div className="flex gap-2">
            <button className="icon-btn sm" disabled={!table.getCanPreviousPage()} onClick={() => table.previousPage()}><ChevronLeft size={14} /></button>
            <button className="icon-btn sm" disabled={!table.getCanNextPage()} onClick={() => table.nextPage()}><ChevronRight size={14} /></button>
          </div>
        </div>
      )}
    </div>
  );
}
