import { useEffect, useState } from "react";
import { Download, MessageCircle, Printer, Share2 } from "lucide-react";

import AlertBanner from "../../components/AlertBanner";
import Modal from "../../components/Modal";
import StatusBadge from "../../components/StatusBadge";
import { useNotification } from "../../context/NotificationContext";
import { BUTTON_VARIANTS, CARD_STYLES } from "../../utils/themeTokens";
import { transportApi, trnDate, trnDateTime, trnError, trnMoney, trnTime } from "./transportApi";

const invoiceFilename = (invoice) =>
  `${String(invoice?.invoice_number || `transport-invoice-${invoice?.id || "document"}`).replace(/[\\/:*?"<>|]/g, "-")}.pdf`;

const whatsAppNumber = (phone) => {
  const digits = String(phone || "").replace(/\D/g, "");
  if (/^[6-9]\d{9}$/.test(digits)) return `91${digits}`;
  if (/^91[6-9]\d{9}$/.test(digits)) return digits;
  return null;
};

const shareText = (invoice) =>
  `Transport Invoice ${invoice.invoice_number}\n` +
  `Booking: ${invoice.booking_number || "—"}\n` +
  `Route: ${invoice.pickup_location || "—"} → ${invoice.drop_location || "—"}\n` +
  `Pickup: ${invoice.pickup_date ? trnDate(invoice.pickup_date) : "—"} ${invoice.pickup_time || ""}\n` +
  `Customer: ${invoice.customer_name || "Guest"}\n` +
  `Vehicle: ${invoice.vehicle_name || "—"}${invoice.vehicle_registration ? ` (${invoice.vehicle_registration})` : ""}\n` +
  `Driver: ${invoice.driver_name || "—"}\n` +
  `Total: ${trnMoney(invoice.total_amount)}\n` +
  `Paid: ${trnMoney(invoice.paid_amount)}\n` +
  `Balance Due: ${trnMoney(invoice.balance_due)}\n` +
  `Payment Status: ${invoice.payment_status}\n\n` +
  "Thank you for choosing our transport service.";

export default function TransportInvoiceDialog({ invoice, onClose }) {
  const { showSuccess, showError } = useNotification();
  const [pdfBlob, setPdfBlob] = useState(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState("");

  useEffect(() => {
    let active = true;
    setPdfBlob(null);
    setPdfError("");
    setPdfLoading(true);
    transportApi.downloadInvoicePdf(invoice.id)
      .then((blob) => {
        if (active) setPdfBlob(blob instanceof Blob && blob.type === "application/pdf" ? blob : new Blob([blob], { type: "application/pdf" }));
      })
      .catch((err) => {
        if (active) setPdfError(trnError(err));
      })
      .finally(() => {
        if (active) setPdfLoading(false);
      });
    return () => { active = false; };
  }, [invoice.id]);

  const downloadPdf = () => {
    if (!pdfBlob) return;
    const url = URL.createObjectURL(pdfBlob);
    const link = document.createElement("a");
    link.href = url;
    link.download = invoiceFilename(invoice);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    showSuccess(`Downloaded ${invoiceFilename(invoice)}.`);
  };

  const printPdf = () => {
    if (!pdfBlob) return;
    const url = URL.createObjectURL(pdfBlob);
    const frame = document.createElement("iframe");
    frame.style.position = "fixed";
    frame.style.width = "0";
    frame.style.height = "0";
    frame.style.border = "0";
    frame.src = url;
    frame.onload = () => {
      frame.contentWindow?.focus();
      frame.contentWindow?.print();
      window.setTimeout(() => {
        URL.revokeObjectURL(url);
        frame.remove();
      }, 60000);
    };
    document.body.appendChild(frame);
  };

  const openWhatsApp = () => {
    const phone = whatsAppNumber(invoice.customer_phone);
    if (!phone) {
      showError("This customer does not have a valid Indian WhatsApp mobile number.");
      return;
    }
    window.open(`https://wa.me/${phone}?text=${encodeURIComponent(shareText(invoice))}`, "_blank", "noopener,noreferrer");
    showSuccess("WhatsApp opened with the transport invoice details. Attach the downloaded PDF before sending.");
  };

  const sharePdf = async () => {
    if (!pdfBlob) return;
    const file = new File([pdfBlob], invoiceFilename(invoice), { type: "application/pdf" });
    const canShareFile = (() => {
      try {
        return typeof navigator.share === "function" && typeof navigator.canShare === "function" && navigator.canShare({ files: [file] });
      } catch {
        return false;
      }
    })();
    if (canShareFile) {
      try {
        await navigator.share({ title: `Transport Invoice ${invoice.invoice_number}`, text: shareText(invoice), files: [file] });
      } catch (err) {
        if (err.name !== "AbortError") showError("Could not share the invoice PDF. Download it to share manually.");
      }
      return;
    }
    downloadPdf();
    openWhatsApp();
  };

  const rows = [
    ["Customer", invoice.customer_name || "Guest"],
    ["Phone", invoice.customer_phone || "—"],
    ["Booking Reference", invoice.booking_number || invoice.source_reference_number || "—"],
    ["Service", invoice.booking_type || "Transport"],
    ["Pickup", invoice.pickup_location || "—"],
    ["Drop-off", invoice.drop_location || "—"],
    ["Pickup Date & Time", `${invoice.pickup_date ? trnDate(invoice.pickup_date) : "—"} · ${invoice.pickup_time ? trnTime(invoice.pickup_time) : "—"}`],
    ["Estimated End", invoice.estimated_end_time ? trnTime(invoice.estimated_end_time) : "—"],
    ["Passengers", invoice.passenger_count ?? "—"],
    ["Distance / Duration", invoice.estimated_distance_km ? `${invoice.estimated_distance_km} km · ${invoice.estimated_duration_minutes} min` : "—"],
    ["Vehicle", invoice.vehicle_name ? `${invoice.vehicle_name}${invoice.vehicle_registration ? ` · ${invoice.vehicle_registration}` : ""}` : "—"],
    ["Driver", invoice.driver_name ? `${invoice.driver_name}${invoice.driver_phone ? ` · ${invoice.driver_phone}` : ""}` : "—"],
  ];

  return (
    <Modal isOpen={Boolean(invoice)} onClose={onClose} title={`Invoice ${invoice.invoice_number}`} size="lg">
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-semibold">Transport Tax Invoice</p>
            <p className="text-[#8A9AB2]">Created {trnDateTime(invoice.created_at)}</p>
          </div>
          <StatusBadge status={invoice.payment_status} size="sm" />
        </div>

        <section className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {rows.map(([label, value]) => (
            <div key={label} className={`${CARD_STYLES.base} !p-2.5`}>
              <p className="text-[10px] font-bold uppercase text-[#8A9AB2]">{label}</p>
              <p className="mt-0.5 font-semibold break-words">{value}</p>
            </div>
          ))}
        </section>

        <section className={`${CARD_STYLES.base} !p-3 space-y-2`}>
          <h3 className="font-bold">Charges</h3>
          <div className="flex justify-between"><span>Transport Fare</span><strong>{trnMoney(invoice.base_price)}</strong></div>
          {Number(invoice.additional_charges) > 0 && <div className="flex justify-between"><span>Additional Charges</span><strong>{trnMoney(invoice.additional_charges)}</strong></div>}
          {Number(invoice.discount_amount) > 0 && <div className="flex justify-between"><span>Discount</span><strong>−{trnMoney(invoice.discount_amount)}</strong></div>}
          <div className="flex justify-between border-t border-[#E5E9F0] dark:border-[#1E293B] pt-2"><span>Subtotal</span><strong>{trnMoney(invoice.subtotal)}</strong></div>
          <div className="flex justify-between"><span>GST ({invoice.gst_rate}%)</span><strong>{trnMoney(invoice.gst_amount)}</strong></div>
          <div className="flex justify-between text-sm"><span className="font-bold">Total</span><strong>{trnMoney(invoice.total_amount)}</strong></div>
          <div className="flex justify-between text-emerald-600"><span>Paid</span><strong>{trnMoney(invoice.paid_amount)}</strong></div>
          <div className="flex justify-between text-orange-600"><span>Balance Due</span><strong>{trnMoney(invoice.balance_due)}</strong></div>
        </section>

        <section>
          <h3 className="mb-2 font-bold">Payment History ({invoice.payments?.length || 0})</h3>
          {invoice.payments?.length ? (
            <div className="space-y-1.5">
              {invoice.payments.map((payment) => (
                <div key={payment.id} className={`${CARD_STYLES.base} flex flex-wrap justify-between gap-2 !p-2.5`}>
                  <span>{payment.payment_method} · {payment.payment_type} · {trnDateTime(payment.paid_at)}{payment.reference_number ? ` · Ref ${payment.reference_number}` : ""}</span>
                  <strong className="text-emerald-600">{trnMoney(payment.amount)}</strong>
                </div>
              ))}
            </div>
          ) : <p className="text-[#8A9AB2]">No payments recorded.</p>}
        </section>

        {pdfLoading && <p className="text-[#8A9AB2]">Preparing invoice PDF...</p>}
        {pdfError && <AlertBanner variant="warning" title="PDF unavailable" message={pdfError} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-[#E5E9F0] dark:border-[#1E293B] pt-3">
          <button type="button" onClick={downloadPdf} disabled={!pdfBlob} className={BUTTON_VARIANTS.secondary}><Download size={14} /> Download</button>
          <button type="button" onClick={printPdf} disabled={!pdfBlob} className={BUTTON_VARIANTS.secondary}><Printer size={14} /> Print</button>
          <button type="button" onClick={openWhatsApp} className={BUTTON_VARIANTS.secondary}><MessageCircle size={14} /> WhatsApp</button>
          <button type="button" onClick={sharePdf} disabled={!pdfBlob} className={BUTTON_VARIANTS.secondary}><Share2 size={14} /> Share PDF</button>
          <button type="button" onClick={onClose} className={BUTTON_VARIANTS.primary}>Close</button>
        </div>
      </div>
    </Modal>
  );
}
