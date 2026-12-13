import { useState, type FormEvent } from "react";
import { toErrorMessage, updateTripHotel } from "../api/client";
import { COMPACT_LABEL_CLASS } from "../components/formFields";
import { TimeField, formatMeridiemTime } from "../components/pickers";
import type { Hotel, HotelSuggestion, ItineraryItem, ItineraryResponse, Trip } from "../types/api";
import Drawer from "./Drawer";
import { KIND_STYLE } from "./TripItinerary";
import usePlaceSearch, { cityCodeFor } from "./usePlaceSearch";

interface EditHotelDrawerProps {
  hotel: Hotel;
  /** 경로의 이 숙소 체크인 카드(도착 예정 시간). 없으면 시간은 고치지 않는다. */
  checkInCard: ItineraryItem | null;
  trip: Trip;
  dates: string[];
  onClose: () => void;
  onSaved: (result: ItineraryResponse & { trip: Trip }) => void;
}

/**
 * 등록 숙소 수정: 숙소명, 위치(장소 다시 검색)·주소, 도착 예정 시간(체크인 카드 시간).
 * 숙박 날짜와 예약서의 체크인·체크아웃 시각은 그대로 두고, 경로의 숙소 카드는 같은 자리에서 바뀐다.
 */
export default function EditHotelDrawer({ hotel, checkInCard, trip, dates, onClose, onSaved }: EditHotelDrawerProps) {
  const [researching, setResearching] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<HotelSuggestion | null>(null);
  const [sessionToken] = useState(() => crypto.randomUUID());
  const [name, setName] = useState(hotel.name);
  const [address, setAddress] = useState(hotel.address);
  const initialTime = checkInCard?.time ?? "";
  const [time, setTime] = useState(initialTime);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const cityCode = hotel.city_code || cityCodeFor(trip, Math.max(0, dates.indexOf(hotel.check_in)), dates.length);
  const { suggestions, searchError } = usePlaceSearch({
    query,
    enabled: researching && !selected,
    sessionToken,
    cityCode,
    kind: "hotel",
  });

  const nameChanged = name.trim() !== hotel.name;
  const addressChanged = !selected && address.trim() !== hotel.address;
  const timeChanged = checkInCard !== null && time !== initialTime;
  const changed = Boolean(selected) || nameChanged || addressChanged || timeChanged;

  const choose = (suggestion: HotelSuggestion) => {
    setSelected(suggestion);
    setName(suggestion.name);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!changed) {
      onClose();
      return;
    }
    if (!name.trim()) {
      setError("숙소명을 입력해 주세요.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const result = await updateTripHotel(trip.id, hotel.id, {
        ...(nameChanged ? { name: name.trim() } : {}),
        ...(addressChanged ? { address: address.trim() } : {}),
        ...(selected ? { place_id: selected.place_id, session_token: sessionToken } : {}),
        ...(timeChanged ? { arrival_time: time || null } : {}),
      });
      onSaved(result);
    } catch (err) {
      setError(toErrorMessage(err));
      setSaving(false);
    }
  };

  const style = KIND_STYLE.hotel;
  const inputClass =
    "w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";

  return (
    <Drawer
      title="숙소 수정"
      onClose={onClose}
      footer={
        <div className="flex gap-2">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 rounded-xl border border-slate-200 py-3 text-sm font-semibold text-slate-600 hover:bg-slate-50"
          >
            취소
          </button>
          <button
            type="submit"
            form="edit-hotel-form"
            disabled={saving || !changed}
            className="flex-1 rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
          >
            {saving ? "저장하는 중..." : "저장"}
          </button>
        </div>
      }
    >
      <form id="edit-hotel-form" onSubmit={submit} className="space-y-5">
        <div>
          <p className={COMPACT_LABEL_CLASS}>숙소 위치</p>
          {selected || !researching ? (
            <div
              className={`flex items-start justify-between gap-2 rounded-xl border px-3 py-2.5 ${
                selected ? "border-indigo-200 bg-indigo-50" : "border-slate-200"
              }`}
            >
              <div className="flex min-w-0 items-start gap-2.5">
                <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs ${style.tile}`}>
                  <i className={style.icon} aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-slate-900">{selected?.name ?? hotel.name}</p>
                  <p className="truncate text-xs text-slate-500">{selected ? selected.description : hotel.address || style.label}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setSelected(null);
                  setName(hotel.name);
                  setResearching(true);
                }}
                className="shrink-0 text-xs font-medium text-indigo-600 hover:underline"
              >
                {selected ? "다시 검색" : "장소 다시 검색"}
              </button>
            </div>
          ) : (
            <>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="숙소 이름을 입력하세요"
                aria-label="숙소 검색"
                autoComplete="off"
                autoFocus
                className={inputClass}
              />
              {suggestions.length > 0 && (
                <ul className="mt-1.5 overflow-hidden rounded-xl border border-slate-200" aria-label="검색 결과">
                  {suggestions.map((suggestion) => (
                    <li key={suggestion.place_id} className="border-t border-slate-100 first:border-t-0">
                      <button
                        type="button"
                        onClick={() => choose(suggestion)}
                        className="block w-full px-3 py-2.5 text-left hover:bg-slate-50"
                      >
                        <span className="block truncate text-sm font-medium text-slate-800">{suggestion.name}</span>
                        <span className="block truncate text-xs text-slate-400">{suggestion.description}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {searchError && <p className="mt-1.5 text-xs text-rose-600">{searchError}</p>}
              <button
                type="button"
                onClick={() => {
                  setResearching(false);
                  setQuery("");
                }}
                className="mt-1.5 text-xs font-medium text-slate-500 hover:text-slate-700"
              >
                검색 취소
              </button>
            </>
          )}
          {selected && (
            <p className="mt-1.5 text-xs text-slate-500">저장하면 주소·지도 위치·전화번호가 새 장소 정보로 바뀌어요.</p>
          )}
        </div>

        <div>
          <label htmlFor="edit-hotel-name" className={COMPACT_LABEL_CLASS}>
            숙소명
          </label>
          <input
            id="edit-hotel-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={150}
            autoComplete="off"
            className={inputClass}
          />
        </div>

        {!selected && (
          <div>
            <label htmlFor="edit-hotel-address" className={COMPACT_LABEL_CLASS}>
              주소
            </label>
            <input
              id="edit-hotel-address"
              value={address}
              onChange={(event) => setAddress(event.target.value)}
              maxLength={255}
              autoComplete="off"
              placeholder="주소를 입력하세요"
              className={inputClass}
            />
            <p className="mt-1.5 text-xs text-slate-400">주소 글자만 고치면 지도 위치는 그대로예요. 위치를 바꾸려면 장소를 다시 검색해 주세요.</p>
          </div>
        )}

        {checkInCard && (
          <div>
            <p className={COMPACT_LABEL_CLASS}>
              도착 예정 시간 <span className="font-normal text-slate-400">(선택)</span>
            </p>
            <TimeField value={time} onChange={setTime} ariaLabel="도착 예정 시간" placeholder="시간 미정" optional compact />
            {hotel.check_in_time && (
              <p className="mt-1.5 text-xs text-slate-400">
                예약 체크인 시각 {formatMeridiemTime(hotel.check_in_time)} · 예약 정보는 그대로 남아요.
              </p>
            )}
          </div>
        )}

        {error && <p className="text-sm text-rose-600">{error}</p>}
      </form>
    </Drawer>
  );
}
