import { useState } from "react";
import { toErrorMessage, validateReservation } from "../api/client";
import type { Destination, FlightBooking, HotelBooking, ReservationKind, ReservationResult } from "../types/api";
import FlightReview from "./FlightReview";
import HotelReview from "./HotelReview";
import ReservationUpload from "./ReservationUpload";
import { emptyFlight, emptyHotel, fillAirportCodes } from "./reservationUtils";

type Step =
  | { phase: "upload" }
  | {
      phase: "review";
      original: FlightBooking | HotelBooking;
      draft: FlightBooking | HotelBooking;
      result: ReservationResult;
      manual: boolean;
      /** 분석 안내(읽지 못한·중복된 이미지) */
      notices?: string[];
    };

interface ReservationFlowProps {
  /** 사용자가 확인을 마쳐 서버 검증을 통과한 예약 정보가 나오면 호출된다(2·3단계가 이 값을 여행 생성·추가에 쓴다). */
  onConfirmed: (result: ReservationResult) => void;
  /** 종류를 고정한다(종류 선택을 숨긴다). 예약 정보로 여행 만들기에서 항공권·숙소 단계마다 쓴다. */
  fixedKind?: ReservationKind;
  /** 이전에 확인한 결과(단계를 오가도 다시 업로드하지 않게) */
  initial?: ReservationResult | null;
  /** 확인 버튼 문구 */
  confirmLabel?: string;
  /** 여행지(숙소 검색을 이 도시 근처로 좁힌다) */
  destinations?: Destination[];
}

/** 서버 검증 응답에는 고른 숙소 위치가 없으므로(화면에서만 쓰는 값) 같은 순서의 숙소에 다시 붙인다. */
const keepPlaces = (result: ReservationResult, draft: FlightBooking | HotelBooking): ReservationResult => {
  if (result.kind !== "hotel") return result;
  const places = (draft as HotelBooking).stays.map((stay) => stay.place ?? null);
  const stays = (result.document as HotelBooking).stays.map((stay, index) => ({ ...stay, place: places[index] }));
  return { ...result, document: { stays } };
};

const KIND_LABEL: Record<ReservationKind, string> = { flight: "항공권", hotel: "숙소" };

/**
 * 예약 확인서 분석 → 확인·수정 → 검증 흐름. 업로드와 확인 화면을 묶은 재사용 컴포넌트다.
 * 여행·항공편·숙소에는 저장하지 않고, 검증된 예약 정보 객체만 onConfirmed로 넘긴다.
 */
export default function ReservationFlow({ onConfirmed, fixedKind, initial = null, confirmLabel = "예약 정보 확인", destinations }: ReservationFlowProps) {
  const [kind, setKind] = useState<ReservationKind>(fixedKind ?? "flight");
  const [step, setStep] = useState<Step>(() =>
    initial
      ? { phase: "review", original: initial.document, draft: initial.document, result: initial, manual: false }
      : { phase: "upload" },
  );
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState("");

  const reset = () => {
    setStep({ phase: "upload" });
    setMessage("");
  };

  const startManual = () =>
    setStep(() => {
      const empty = kind === "flight" ? emptyFlight() : emptyHotel();
      return { phase: "review", original: empty, draft: empty, result: { kind, document: empty, valid: false, errors: [], warnings: [] }, manual: true };
    });

  /**
   * 분석이 끝나면 확인 화면으로 넘어간다. 항공권은 비어 있는 공항 코드를 공항 이름으로 채우고(하나로 특정될 때만),
   * 채운 값으로 다시 검증해(모델 호출 없음) 오류 표시를 맞춘다.
   */
  const showAnalyzed = async (result: ReservationResult) => {
    let reviewed = result;
    if (result.kind === "flight") {
      const { document, filled } = fillAirportCodes(result.document as FlightBooking);
      if (filled.length > 0) {
        try {
          reviewed = await validateReservation(result.kind, document);
        } catch {
          reviewed = { ...result, document }; // 다시 검증하지 못해도 확인 버튼에서 검증한다.
        }
      }
    }
    setStep({ phase: "review", original: result.document, draft: reviewed.document, result: reviewed, manual: false, notices: result.notices });
  };

  const confirm = async () => {
    if (step.phase !== "review") return;
    setChecking(true);
    setMessage("");
    try {
      const result = keepPlaces(await validateReservation(kind, step.draft), step.draft);
      setStep({ ...step, draft: result.document, result });
      if (result.valid) onConfirmed(result);
      else setMessage("입력 칸의 오류를 고친 뒤 다시 확인해 주세요.");
    } catch (error) {
      setMessage(toErrorMessage(error));
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="space-y-4">
      {!fixedKind && (
      <div className="inline-flex rounded-xl bg-slate-100 p-0.5" role="group" aria-label="예약 종류">
        {(["flight", "hotel"] as const).map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => {
              setKind(item);
              reset();
            }}
            aria-pressed={kind === item}
            className={`rounded-[10px] px-4 py-1.5 text-sm font-semibold transition-colors ${
              kind === item ? "bg-white text-indigo-700 shadow-sm" : "text-slate-500 hover:text-slate-700"
            }`}
          >
            {KIND_LABEL[item]}
          </button>
        ))}
      </div>
      )}

      {step.phase === "upload" ? (
        <ReservationUpload
          key={kind}
          kind={kind}
          onManual={startManual}
          onAnalyzed={showAnalyzed}
        />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm text-slate-600">
              {step.manual
                ? "예약 정보를 직접 입력해 주세요."
                : "문서에서 읽은 값이에요. 비어 있거나 틀린 값은 고쳐 주세요."}
            </p>
            <button type="button" onClick={reset} className="text-sm font-medium text-slate-500 hover:text-slate-800">
              다시 업로드
            </button>
          </div>
          {step.notices && step.notices.length > 0 && (
            <ul className="space-y-0.5 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700" role="status">
              {step.notices.map((notice) => (
                <li key={notice}>{notice}</li>
              ))}
            </ul>
          )}

          {kind === "flight" ? (
            <FlightReview
              original={step.original as FlightBooking}
              value={step.draft as FlightBooking}
              errors={step.result.errors}
              warnings={step.result.warnings}
              onChange={(draft) => setStep({ ...step, draft })}
            />
          ) : (
            <HotelReview
              original={step.original as HotelBooking}
              value={step.draft as HotelBooking}
              destinations={destinations}
              errors={step.result.errors}
              warnings={step.result.warnings}
              onChange={(draft) => setStep({ ...step, draft })}
            />
          )}

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={confirm}
              disabled={checking}
              className="rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:bg-slate-200 disabled:text-slate-400"
            >
              {checking ? "확인 중…" : confirmLabel}
            </button>
            {message && (
              <p role="alert" className="text-sm text-rose-600">
                {message}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
