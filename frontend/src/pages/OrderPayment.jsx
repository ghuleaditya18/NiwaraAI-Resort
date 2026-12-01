import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, CreditCard, LoaderCircle, Receipt } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";

import PageHeader from "../components/PageHeader";
import { useNotification } from "../context/NotificationContext";
import { getDiningSession, recordDiningSessionPayment } from "../services/diningSessionService";
import { getOrderById, recordOrderPayment } from "../services/orderService";

const METHODS = ["Cash", "UPI", "Card", "Net Banking"];
const money = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 2,
}).format(Number(value || 0));

const errorText = (error) => {
  const detail = error?.response?.data?.detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join(", ");
  return typeof detail === "string" ? detail : error?.message || "Payment could not be recorded.";
};

const requestId = () => globalThis.crypto?.randomUUID?.()
  || `payment-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;

export default function OrderPayment() {
  const { orderId } = useParams();
  const navigate = useNavigate();
  const { showSuccess, showError } = useNotification();
  const requestKey = useRef(requestId());
  const [order, setOrder] = useState(null);
  const [session, setSession] = useState(null);
  const [method, setMethod] = useState("UPI");
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      try {
        const record = await getOrderById(orderId);
        let dining = null;
        if (record.dining_session_id) dining = await getDiningSession(record.dining_session_id);
        if (!active) return;
        setOrder(record);
        setSession(dining);
      } catch (loadError) {
        if (active) setError(errorText(loadError));
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => { active = false; };
  }, [orderId]);

  const isSession = Boolean(order?.dining_session_id);
  const sessionTotal = useMemo(() => {
    const subtotal = Number(session?.session_subtotal || 0);
    return Math.round(subtotal * 1.08 * 100) / 100;
  }, [session?.session_subtotal]);
  const balanceDue = isSession
    ? Number(session?.invoice_id ? session.invoice_balance_due : sessionTotal)
    : Number(order?.outstanding_balance ?? order?.total_amount ?? 0);
  const canPay = isSession
    ? Boolean(session && session.status !== "Closed" && (session.orders || []).length > 0
      && (session.orders || []).every((item) => ["Served", "Completed", "Cancelled"].includes(item.status))
      && (session.orders || []).some((item) => item.status !== "Cancelled"))
    : order?.status === "Served";

  useEffect(() => {
    if (!loading && balanceDue > 0) setAmount(balanceDue.toFixed(2));
  }, [loading, balanceDue]);

  const goToOrder = () => navigate("/orders");

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    const numericAmount = Number(amount);
    if (!Number.isFinite(numericAmount) || numericAmount <= 0 || numericAmount > balanceDue + 0.001) {
      setError(`Enter an amount greater than zero and no more than ${money(balanceDue)}.`);
      return;
    }
    if (!canPay) {
      setError(isSession
        ? "Every active order in this dining session must be served before payment."
        : "Payment is available after the order has been served.");
      return;
    }

    setSubmitting(true);
    try {
      let invoiceId;
      if (isSession) {
        const result = await recordDiningSessionPayment(session.id, {
          amount: numericAmount,
          payment_method: method,
          reference_number: reference.trim() || null,
          gst_rate: 8,
          client_request_id: requestKey.current,
        });
        invoiceId = result.invoice_id;
      } else {
        const updated = await recordOrderPayment(order.id, {
          amount: numericAmount,
          payment_method: method,
          reference_number: reference.trim() || null,
          client_request_id: requestKey.current,
        });
        invoiceId = updated.invoice_id;
      }
      if (!invoiceId) throw new Error("Payment was recorded, but the invoice reference was not returned. Open Invoices to retrieve it.");
      showSuccess("Payment recorded and invoice generated.", "Payment Complete");
      navigate("/invoices", { replace: true, state: { openInvoiceId: invoiceId } });
    } catch (submitError) {
      const message = errorText(submitError);
      setError(message);
      showError(message, "Payment Failed");
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl p-4 sm:p-6">
      <PageHeader
        title="Create Payment"
        description="Record payment for a served order and open its invoice."
        actions={<button type="button" onClick={goToOrder} className="inline-flex items-center gap-2 rounded-lg border border-stone-300 px-3 py-2 text-sm font-semibold text-stone-700 dark:border-stone-700 dark:text-stone-200"><ArrowLeft size={16} />Back to Orders</button>}
      />

      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm dark:border-stone-800 dark:bg-[#151D29]">
        {loading ? (
          <div className="flex items-center gap-2 py-10 text-sm text-stone-500"><LoaderCircle className="animate-spin" size={18} />Loading order details…</div>
        ) : !order ? (
          <div className="py-6 text-sm text-red-700">{error || "Order not found."}</div>
        ) : (
          <>
            <div className="mb-5 rounded-xl bg-stone-50 p-4 dark:bg-stone-900/60">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-xs font-bold uppercase tracking-wide text-stone-500">{isSession ? "Dining session" : "Order"}</p>
                  <h2 className="mt-1 text-lg font-bold text-stone-900 dark:text-white">{isSession ? session?.session_reference : order.order_number}</h2>
                  <p className="mt-1 text-sm text-stone-600 dark:text-stone-300">{order.customer_name} · Table {order.table_number}{isSession ? ` · ${session?.guest_count} guest(s)` : ""}</p>
                  <p className="mt-1 text-sm text-stone-500">Status: {isSession ? session?.status : order.status}</p>
                </div>
                <Receipt className="mt-1 text-amber-600" size={22} />
              </div>
              <div className="mt-4 flex items-center justify-between border-t border-stone-200 pt-3 dark:border-stone-700">
                <span className="text-sm text-stone-600 dark:text-stone-300">Balance due{isSession && !session?.invoice_id ? " (includes 8% GST)" : ""}</span>
                <strong className="text-xl text-stone-900 dark:text-white">{money(balanceDue)}</strong>
              </div>
            </div>

            {!canPay && <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">{isSession ? "Serve all active orders in this session before collecting payment." : `Payment is available when the order is Served. Current stage: ${order.status}.`}</div>}
            {isSession && session?.status === "Bill Requested" && session?.payment_status !== "Paid" && <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">This session already has an invoice. Payment will be applied to its outstanding balance.</div>}
            {balanceDue <= 0 && <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">This order is already fully paid.</div>}
            {error && order && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

            <form onSubmit={handleSubmit} className="space-y-4">
              <label className="block text-sm font-semibold text-stone-800 dark:text-stone-100">Payment amount
                <input type="number" min="0.01" max={balanceDue} step="0.01" required value={amount} onChange={(event) => setAmount(event.target.value)} disabled={!canPay || balanceDue <= 0 || submitting} className="mt-1.5 w-full rounded-lg border border-stone-300 bg-white px-3 py-2.5 font-normal dark:border-stone-700 dark:bg-[#0D1420]" />
              </label>
              <label className="block text-sm font-semibold text-stone-800 dark:text-stone-100">Payment method
                <select value={method} onChange={(event) => setMethod(event.target.value)} disabled={!canPay || balanceDue <= 0 || submitting} className="mt-1.5 w-full rounded-lg border border-stone-300 bg-white px-3 py-2.5 font-normal dark:border-stone-700 dark:bg-[#0D1420]">{METHODS.map((value) => <option key={value}>{value}</option>)}</select>
              </label>
              <label className="block text-sm font-semibold text-stone-800 dark:text-stone-100">Reference number <span className="font-normal text-stone-500">(optional)</span>
                <input type="text" maxLength={100} value={reference} onChange={(event) => setReference(event.target.value)} disabled={!canPay || balanceDue <= 0 || submitting} placeholder="UPI or card transaction reference" className="mt-1.5 w-full rounded-lg border border-stone-300 bg-white px-3 py-2.5 font-normal dark:border-stone-700 dark:bg-[#0D1420]" />
              </label>
              <div className="flex flex-wrap justify-end gap-2 border-t border-stone-200 pt-4 dark:border-stone-700">
                <button type="button" onClick={goToOrder} className="rounded-lg border border-stone-300 px-4 py-2.5 text-sm font-semibold dark:border-stone-700">Cancel</button>
                <button type="submit" disabled={!canPay || balanceDue <= 0 || submitting} className="inline-flex items-center gap-2 rounded-lg bg-amber-500 px-4 py-2.5 text-sm font-bold text-stone-950 disabled:cursor-not-allowed disabled:opacity-50">{submitting ? <LoaderCircle className="animate-spin" size={17} /> : <CreditCard size={17} />}{submitting ? "Processing payment…" : "Complete Payment"}</button>
              </div>
            </form>
          </>
        )}
      </section>
    </div>
  );
}
