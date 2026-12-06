"use client";

import { useState } from "react";
import { Package, Pencil, Plus } from "lucide-react";
import { MoneyDisplay, StatusBadge } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { ApiListPage } from "@/components/shell/api-list-page";
import { PackageFormDialog, type PackageRow } from "@/components/billing/package-form-dialog";
import { NoticeBar } from "@/components/network/network-ui";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { statusVariant } from "@/lib/format";
import { speedDisplay } from "@/lib/package-format";
import { useFormatValidity } from "@/lib/use-format-validity";
import { MANAGEMENT } from "@/components/workspace/nav-config";

export default function PackagesPage() {
  const t = useTranslations("lists.packages");
  const formatValidity = useFormatValidity();
  const me = useCurrentUser();
  const roles = me.state === "success" ? (me.data?.data.roles ?? []) : [];
  const canManage = roles.some((r) => MANAGEMENT.includes(r));
  // A new key remounts the list so it refetches after a save.
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<PackageRow | "new" | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  return (
    <>
      <ApiListPage<PackageRow>
        key={version}
        title={t("title")}
        description={t("description")}
        apiPath="/api/v1/packages"
        searchPlaceholder={t("search")}
        actions={
          canManage && (
            <button
              type="button"
              onClick={() => setEditing("new")}
              className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold"
            >
              <Plus size={16} aria-hidden /> {t("create")}
            </button>
          )
        }
        columns={[
          {
            key: "name",
            header: t("package"),
            render: (r) => (
              <span className="flex flex-col">
                <span className="font-medium">{r.name}</span>
                {r.activation_type === "first_use" && (
                  <span className="text-on-surface-variant text-xs">{t("onFirstUse")}</span>
                )}
              </span>
            ),
          },
          { key: "price_tzs", header: t("price"), align: "right", render: (r) => <MoneyDisplay amount={r.price_tzs} /> },
          { key: "validity", header: t("validity"), render: (r) => formatValidity(r.duration_minutes) ?? t("noExpiry") },
          { key: "download", header: t("download"), render: (r) => speedDisplay(r.download_speed_kbps) ?? t("uncapped") },
          { key: "upload", header: t("upload"), render: (r) => speedDisplay(r.upload_speed_kbps) ?? t("uncapped") },
          {
            key: "access_types",
            header: t("accessTypes"),
            render: (r) => (r.access_types ?? []).map((a) => t(`accessType.${a}`)).join(" · "),
          },
          {
            key: "status",
            header: t("status"),
            render: (r) => <StatusBadge variant={statusVariant(r.status)} label={t(`statusOption.${r.status}`)} />,
          },
          ...(canManage
            ? [
                {
                  key: "actions",
                  header: t("actions"),
                  align: "right" as const,
                  render: (r: PackageRow) => (
                    <button
                      type="button"
                      onClick={() => setEditing(r)}
                      className="text-primary inline-flex items-center gap-1 text-sm font-semibold"
                      aria-label={`${t("edit")} ${r.name}`}
                    >
                      <Pencil size={14} aria-hidden /> {t("edit")}
                    </button>
                  ),
                },
              ]
            : []),
        ]}
        emptyIcon={<Package size={28} />}
        emptyTitle={t("empty")}
        emptyDescription={t("emptyBody")}
      >
        <NoticeBar notice={notice} />
      </ApiListPage>

      {editing !== null && (
        <PackageFormDialog
          key={editing === "new" ? "new" : editing.id}
          open
          pkg={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(created) => {
            setEditing(null);
            setNotice({ tone: "success", text: created ? t("createdNotice") : t("saved") });
            setVersion((v) => v + 1);
          }}
        />
      )}
    </>
  );
}
