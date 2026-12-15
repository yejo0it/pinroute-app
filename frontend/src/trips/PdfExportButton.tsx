import { useState } from "react";
import { downloadTripPdf, toErrorMessage } from "../api/client";
import type { Trip } from "../types/api";

const BUTTON_CLASS =
  "flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-50 disabled:opacity-60";

/** 여행 제목 오른쪽의 'PDF로 내보내기': 누르면 바로 여행 일정 PDF를 내려받는다(여행을 함께 쓰는 회원 모두). */
export default function PdfExportButton({ trip }: { trip: Trip }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const savePdf = async () => {
    setSaving(true);
    setError("");
    try {
      await downloadTripPdf(trip.id);
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="relative">
      <button type="button" onClick={savePdf} disabled={saving} className={BUTTON_CLASS}>
        <i className={`fas ${saving ? "fa-spinner fa-spin" : "fa-file-pdf"} text-xs`} aria-hidden="true" />
        {saving ? "PDF 만드는 중..." : "PDF로 내보내기"}
      </button>
      {error && (
        <p
          role="alert"
          className="absolute left-0 top-full z-20 mt-1.5 w-64 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-600 shadow-sm sm:left-auto sm:right-0"
        >
          {error}
        </p>
      )}
    </div>
  );
}
