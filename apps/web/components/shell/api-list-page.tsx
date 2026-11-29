"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { DataTable, ErrorState, PageHeader, SearchInput, type DataTableColumn } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";

export interface ApiListEnvelope<T> {
  success: boolean;
  data: T[];
  meta: { page: number; page_size: number; total: number; total_pages: number };
}

export interface ApiListPageProps<T extends { id: string }> {
  title: string;
  description?: string;
  actions?: ReactNode;
  /** Real tenant-scoped list endpoint, e.g. "/api/v1/customers". */
  apiPath: string;
  /** Fixed query params for this page, e.g. { status: "active" }. */
  query?: Record<string, string>;
  columns: DataTableColumn<T>[];
  emptyIcon?: ReactNode;
  emptyTitle: string;
  emptyDescription?: string;
  /** Shown only when the endpoint supports search. */
  searchPlaceholder?: string;
  pageSize?: number;
  /** Content between the header and the table (summary tiles, notices). */
  children?: ReactNode;
}

/**
 * List page backed by a real paginated API (`{success, data, meta}`
 * envelope). Server-side search (debounced) and pagination; every row
 * comes from the caller's own tenant, scoped by the API — never filtered
 * client-side.
 */
export function ApiListPage<T extends { id: string }>({
  title,
  description,
  actions,
  apiPath,
  query,
  columns,
  emptyIcon,
  emptyTitle,
  emptyDescription,
  searchPlaceholder,
  pageSize = 20,
  children,
}: ApiListPageProps<T>) {
  const t = useTranslations("common");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  // The search actually applied to the request. Compared before acting so
  // the debounce firing on mount (or on whitespace-only edits) never resets
  // the page the user has navigated to.
  const appliedSearch = useRef("");

  useEffect(() => {
    const handle = setTimeout(() => {
      const next = searchInput.trim();
      if (next === appliedSearch.current) return;
      appliedSearch.current = next;
      setSearch(next);
      setPage(1);
    }, 300);
    return () => clearTimeout(handle);
  }, [searchInput]);

  const path = useMemo(() => {
    const qs = new URLSearchParams({ page: String(page), page_size: String(pageSize), ...query });
    if (search) qs.set("search", search);
    return `${apiPath}?${qs.toString()}`;
  }, [apiPath, page, pageSize, query, search]);

  const { state, data, error, refetch } = useApiQuery<ApiListEnvelope<T>>(path);
  const header = <PageHeader title={title} description={description} actions={actions} />;

  if (state === "error") {
    const forbidden = error?.status === 403;
    return (
      <div className="flex flex-col gap-6">
        {header}
        <ErrorState
          title={forbidden ? t("noAccessTitle") : t("loadErrorTitle")}
          description={forbidden ? t("noAccessBody") : error?.message}
          onRetry={forbidden ? undefined : refetch}
        />
      </div>
    );
  }

  const rows = data?.data ?? [];
  const meta = data?.meta;
  const tableState = state === "loading" ? "loading" : rows.length === 0 ? "empty" : "success";

  return (
    <div className="flex flex-col gap-6">
      {header}
      {children}

      {searchPlaceholder && (
        <SearchInput
          placeholder={searchPlaceholder}
          aria-label={searchPlaceholder}
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          containerClassName="max-w-sm"
        />
      )}

      <DataTable<T>
        columns={columns}
        rows={rows}
        state={tableState}
        emptyState={{
          icon: emptyIcon,
          title: search ? t("noResults") : emptyTitle,
          description: search ? t("nothingMatches", { query: search }) : emptyDescription,
        }}
      />

      {meta && meta.total_pages > 1 && (
        <nav className="flex items-center justify-between text-sm" aria-label={t("pagination")}>
          <span className="text-on-surface-variant">
            {t("pageOf", { page: meta.page, pages: meta.total_pages, total: meta.total })}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              className="border-outline-variant rounded-lg border px-3 py-1.5 disabled:opacity-50"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              {t("previous")}
            </button>
            <button
              type="button"
              className="border-outline-variant rounded-lg border px-3 py-1.5 disabled:opacity-50"
              disabled={page >= meta.total_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              {t("next")}
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
