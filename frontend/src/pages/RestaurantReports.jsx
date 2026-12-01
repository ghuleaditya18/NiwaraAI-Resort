import { useCallback, useEffect, useState } from "react";
import { Download, Search } from "lucide-react";

import AlertBanner from "../components/AlertBanner";
import PageHeader from "../components/PageHeader";
import StatusBadge from "../components/StatusBadge";
import { useNotification } from "../context/NotificationContext";
import VillaDataTable from "../modules/villas/VillaDataTable";
import api from "../services/api";
import { BUTTON_VARIANTS, CARD_STYLES, INPUT_STYLES } from "../utils/themeTokens";

const REPORT_TYPES = [
  { key: "orders", label: "Orders Log" },
  { key: "menu_sales", label: "Menu Sales" },
  { key: "revenue", label: "Revenue & Invoices" },
  { key: "tables", label: "Table Utilization" },
  { key: "inventory", label: "Inventory Valuation" },
  { key: "customers", label: "Customers Summary" },
  { key: "staff", label: "Staff Activity" },
  { key: "cancellations", label: "Cancelled Orders" },
];

const STATUS_OPTIONS_BY_TYPE = {
  orders: ["Pending", "Confirmed", "Preparing", "Ready", "Served", "Completed", "Cancelled"],
  revenue: ["Pending", "Partially Paid", "Paid"],
  inventory: ["In Stock", "Low Stock", "Out of Stock"],
};

function kolkataIsoDate(offsetDays = 0) {
  const d = new Date(Date.now() + offsetDays * 86400000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(d);
}

function formatReportCell(key, val) {
  if (val === null || val === undefined || val === "") return "—";
  if (
    typeof val === "number" &&
    /(amount|price|sales|revenue|gst|subtotal|balance|paid|spend|cost|value)/i.test(key)
  ) {
    return `₹${Number(val).toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }
  return String(val);
}

export default function RestaurantReports() {
  const { showSuccess, showError } = useNotification();
  const [reportType, setReportType] = useState("orders");
  const [dateFrom, setDateFrom] = useState(kolkataIsoDate(-30));
  const [dateTo, setDateTo] = useState(kolkataIsoDate(0));
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.get("/api/reports", {
        params: {
          report_type: reportType,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          status: statusFilter || undefined,
          search: search.trim() || undefined,
          page,
          page_size: 15,
        },
      });
      setReport(res.data);
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || "Failed to load restaurant report.");
    } finally {
      setLoading(false);
    }
  }, [reportType, dateFrom, dateTo, statusFilter, search, page]);

  useEffect(() => {
    loadReport();
  }, [loadReport]);

  const handleExportCsv = async () => {
    setExporting(true);
    try {
      const res = await api.get("/api/reports/export", {
        params: {
          report_type: reportType,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          status: statusFilter || undefined,
          search: search.trim() || undefined,
        },
        responseType: "blob",
      });
      const url = URL.createObjectURL(new Blob([res.data], { type: "text/csv;charset=utf-8;" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `restaurant-${reportType}-report.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      showSuccess("Restaurant report exported to CSV.");
    } catch (err) {
      showError(err?.response?.data?.detail || err?.message || "Failed to export CSV.");
    } finally {
      setExporting(false);
    }
  };

  const items = report?.items || [];
  const summary = report?.summary || {};
  const backendCols = report?.columns || [];
  const statusOptions = STATUS_OPTIONS_BY_TYPE[reportType] || null;

  const columns =
    backendCols.length > 0
      ? backendCols.map((col) => ({
          key: col.key,
          label: col.label,
          align:
            typeof items[0]?.[col.key] === "number"
              ? "right"
              : /(status|availability)/i.test(col.key)
              ? "center"
              : "left",
          cellClassName:
            /(number|sku|code)/i.test(col.key)
              ? "font-mono font-bold whitespace-nowrap"
              : typeof items[0]?.[col.key] === "number"
              ? "tabular-nums font-semibold whitespace-nowrap"
              : "",
          render: (row) => {
            const val = row[col.key];
            if (/(status|availability|stock_status)/i.test(col.key) && val && val !== "—") {
              return <StatusBadge status={String(val)} label={String(val)} size="sm" />;
            }
            return formatReportCell(col.key, val);
          },
        }))
      : [{ key: "empty", label: "Report Data", render: () => "—" }];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Restaurant Operational Reports"
        description="Analyze orders, menu sales, invoice revenue, table usage, inventory valuation, customers, staff, and cancellations."
        actions={
          <button
            type="button"
            onClick={handleExportCsv}
            disabled={exporting}
            className={BUTTON_VARIANTS.primary}
          >
            <Download size={15} />
            <span>{exporting ? "Exporting..." : "Export CSV"}</span>
          </button>
        }
      />

      {error && (
        <AlertBanner
          variant="error"
          title="Report Error"
          message={error}
          onDismiss={() => setError("")}
        />
      )}

      <div className={`${CARD_STYLES.base} w-fit max-w-full !p-2 flex flex-wrap gap-1.5`}>
        {REPORT_TYPES.map((rt) => (
          <button
            key={rt.key}
            type="button"
            onClick={() => {
              setReportType(rt.key);
              setStatusFilter("");
              setPage(1);
            }}
            className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
              reportType === rt.key
                ? "bg-[#30251C] text-[#FFB02E] border border-[#F59E0B]/40"
                : "border border-[#E5E9F0] dark:border-[#1E293B] text-stone-600 dark:text-[#8A9AB2]"
            }`}
          >
            {rt.label}
          </button>
        ))}
      </div>

      <div className={`${CARD_STYLES.base} w-fit max-w-full !p-2.5 flex flex-wrap items-end gap-2.5`}>
        <div>
          <label className="block text-[11px] font-semibold mb-1">From Date</label>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => {
              setDateFrom(e.target.value);
              setPage(1);
            }}
            className={`${INPUT_STYLES.base} !w-auto !py-1.5 text-xs`}
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold mb-1">To Date</label>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => {
              setDateTo(e.target.value);
              setPage(1);
            }}
            className={`${INPUT_STYLES.base} !w-auto !py-1.5 text-xs`}
          />
        </div>
        {statusOptions && (
          <div>
            <label className="block text-[11px] font-semibold mb-1">Status</label>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className={`${INPUT_STYLES.select} !w-auto min-w-[130px] !py-1.5 text-xs`}
            >
              <option value="">All Statuses</option>
              {statusOptions.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
        )}
        <div className="relative w-full sm:w-52">
          <Search
            size={14}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-stone-400"
          />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search records..."
            className={`${INPUT_STYLES.base} w-full pl-8 !py-1.5 text-xs`}
          />
        </div>
        {Object.entries(summary).map(([k, val]) => (
          <div
            key={k}
            className="rounded-xl bg-[#F8FAFC] dark:bg-[#151D29] border border-[#E5E9F0] dark:border-[#1E293B] px-3 py-1.5"
          >
            <p className="text-[10px] font-bold uppercase text-[#8A9AB2]">
              {k.replace(/_/g, " ")}
            </p>
            <p className="text-sm font-bold tabular-nums">{String(val)}</p>
          </div>
        ))}
      </div>

      <VillaDataTable
        columns={columns}
        rows={items}
        rowKey={(_, idx) => `${reportType}-${idx}`}
        loading={loading}
        emptyTitle="No report records for selected filters"
        tableMinWidth="min-w-[780px]"
        pagination={
          (report?.total_records ?? 0) > 0
            ? {
                currentPage: report?.page || 1,
                totalPages: report?.total_pages || 1,
                totalRecords: report?.total_records || 0,
                pageSize: report?.page_size || 15,
                onPageChange: setPage,
              }
            : undefined
        }
      />
    </div>
  );
}
