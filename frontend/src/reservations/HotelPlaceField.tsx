import { useState } from "react";
import { getHotelDetails, toErrorMessage } from "../api/client";
import { TextInput } from "../components/formFields";
import usePlaceSearch from "../trips/usePlaceSearch";
import type { HotelPlacePick, HotelSuggestion } from "../types/api";

interface HotelPlaceFieldProps {
  id: string;
  /** 예약 확인서에서 읽은(또는 입력한) 숙소 이름. 검색어의 기본값이다. */
  name: string | null;
  /** 이 도시 근처에서 찾는다. 모르면 빈 문자열 */
  cityCode: string;
  place: HotelPlacePick | null;
  onPick: (place: HotelPlacePick, item: HotelSuggestion) => void;
  onClear: () => void;
}

/**
 * 숙소 위치 선택: 예약 확인서의 숙소 이름으로 바로 검색해 후보를 보여 주고, 고르면 주소·좌표를 연결한다(지도 마커에 쓴다).
 * 직접 등록의 숙소 검색과 같은 Google Places 자동완성이며, 검색어를 고치면 다시 찾는다. 고르지 않아도 다음으로 갈 수 있다.
 */
export default function HotelPlaceField({ id, name, cityCode, place, onPick, onClear }: HotelPlaceFieldProps) {
  // 검색어를 직접 고치기 전에는 숙소 이름을 따라간다.
  const [typed, setTyped] = useState<string | null>(null);
  const [sessionToken, setSessionToken] = useState(() => crypto.randomUUID());
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState("");
  const query = typed ?? name ?? "";
  const { suggestions, searchError } = usePlaceSearch({
    query,
    enabled: !place,
    sessionToken,
    cityCode: cityCode || undefined,
    kind: "hotel",
  });

  const pick = async (item: HotelSuggestion) => {
    setPicking(true);
    setError("");
    try {
      const detail = await getHotelDetails(item.place_id, sessionToken);
      setSessionToken(crypto.randomUUID()); // 상세를 받으면 검색 세션이 끝난다.
      setTyped(null);
      onPick({ ...detail, address: detail.address || item.description }, item);
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setPicking(false);
    }
  };

  if (place) {
    return (
      <p className="flex flex-wrap items-center gap-x-2 text-xs text-emerald-700 sm:col-span-2">
        <span>
          <i className="fas fa-map-marker-alt mr-1" aria-hidden="true" />
          위치 연결됨 · {place.address}
        </span>
        <button type="button" onClick={onClear} className="font-medium text-slate-500 hover:text-slate-800">
          다시 선택
        </button>
      </p>
    );
  }

  const message = error || searchError;
  return (
    <div className="rounded-xl bg-slate-50 p-3 sm:col-span-2">
      <label htmlFor={id} className="mb-1.5 block text-xs font-semibold text-slate-500">
        숙소 검색
      </label>
      <TextInput
        compact
        id={id}
        type="text"
        value={query}
        placeholder="숙소 이름으로 검색해 주세요"
        autoComplete="off"
        onChange={(event) => setTyped(event.target.value)}
      />
      {message && <p className="mt-2 text-xs text-rose-600">{message}</p>}
      {suggestions.length > 0 && (
        <ul className="mt-2 max-h-56 space-y-1 overflow-y-auto" aria-label="숙소 검색 결과">
          {suggestions.map((item) => (
            <li key={item.place_id}>
              <button
                type="button"
                onClick={() => pick(item)}
                disabled={picking}
                className="w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-white disabled:opacity-50"
              >
                <span className="block truncate font-medium text-slate-800">{item.name}</span>
                <span className="block truncate text-xs text-slate-500">{item.description}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-xs text-slate-400">숙소를 고르면 주소와 지도 위치가 연결돼요.</p>
    </div>
  );
}
