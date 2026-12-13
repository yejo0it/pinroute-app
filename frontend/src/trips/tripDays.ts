import { findAirport } from "../onboarding/airports";
import { findCityByCode } from "../onboarding/cities";
import type { Airport, FlightSegmentInfo, Hotel, ItineraryCardInput, ItineraryItem, ItineraryStop, Trip } from "../types/api";
import { addDays, formatShortDot, parseISODate, toISODate } from "../utils/date";

export type StopKind = ItineraryStop["kind"];

/** 핀 색 구분: 공항·숙소·여행지, 장소는 유형(관광지·식당·카페)별 */
export type PinKind = Exclude<StopKind, "place"> | "sight" | "restaurant" | "cafe";

/** 위치의 핀 색 구분. 장소는 카드 유형을 따른다. */
export const pinKind = (item: ItineraryItem, stop: ItineraryStop): PinKind => {
  if (stop.kind !== "place") return stop.kind;
  return item.kind === "restaurant" || item.kind === "cafe" ? item.kind : "sight";
};

/** 지도에 찍는 번호 핀 */
export interface RoutePoint {
  order: number;
  kind: PinKind;
  label: string;
  lat: number;
  lng: number;
}

const ORDINALS = ["첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째"];

/** 0 -> "첫째 날", 10 -> "11일차" */
export const dayLabel = (index: number) => (ORDINALS[index] ? `${ORDINALS[index]} 날` : `${index + 1}일차`);

/** 여행 기간의 날짜들 ("YYYY-MM-DD") */
export function tripDates(trip: Trip): string[] {
  const dates: string[] = [];
  for (let date = parseISODate(trip.start_date); toISODate(date) <= trip.end_date; date = addDays(date, 1)) {
    dates.push(toISODate(date));
  }
  return dates;
}

/** 공항을 입력하지 않은 항공편의 위치 이름 */
const UNKNOWN_AIRPORT = "공항 미지정";

const airportStop = (airport: Airport | null | undefined, caption: string): ItineraryStop => {
  const found = airport ? findAirport(airport.code, airport.name) : undefined;
  return { kind: "airport", caption, label: airport?.name ?? UNKNOWN_AIRPORT, lat: found?.lat, lng: found?.lng };
};

const hotelCard = (hotel: Hotel, day: string, label: string, subtitle = ""): ItineraryCardInput => ({
  day,
  kind: "hotel",
  title: hotel.name,
  // 예약 확인서에 적힌 확정 시각은 그대로 보여 준다(체크인·체크아웃 날만).
  time: (label === "체크인" ? hotel.check_in_time : label === "체크아웃" ? hotel.check_out_time : null) ?? "",
  time_label: label,
  subtitle,
  stops: [{ kind: "hotel", caption: label, label: hotel.address || hotel.name, lat: hotel.latitude, lng: hotel.longitude }],
  phone: hotel.phone ?? "",
  place_id: hotel.place_id, // 장소 사진을 보여 주는 데 쓴다(새로 만드는 카드부터).
});

/**
 * 상세 화면을 처음 열 때 저장할 항공편·숙소 카드 (서버가 한 번만 저장한다).
 * - 가는 편: 출국일 / 오는 편: 귀국일
 * - 숙소: 체크인 날(체크인), 사이 날(숙박), 체크아웃 날(체크아웃)
 * 하루 안의 순서: 체크아웃 → 가는 편 → 숙박 → 체크인 → 오는 편
 */
/** 예약 정보로 만든 여행의 비행 구간 카드: 구간마다 출발 날짜(현지)에 출발 시각으로, 도착이 다른 날이면 함께 적는다. */
/** 공항 이름이 없는 구간: 앱 공항 목록의 이름, 없으면 코드 */
const airportName = (code: string) => findAirport(code, "")?.name ?? code;

/** 항공편 카드의 도착 표시: "도착 10:00", 출발과 다른 날이면 날짜도 함께. 시각을 모르면 빈 문자열 */
const arrivalText = (departureDay: string, arrivalDay: string | null, arrivalTime: string | null) =>
  arrivalTime ? `도착 ${arrivalDay && arrivalDay !== departureDay ? `${formatShortDot(arrivalDay)} ` : ""}${arrivalTime}` : "";

export const segmentCard = (segment: FlightSegmentInfo): ItineraryCardInput => {
  const outbound = segment.direction === "outbound";
  const arrival = arrivalText(segment.departure_date, segment.arrival_date, segment.arrival_time);
  return {
    day: segment.departure_date,
    kind: "flight",
    title: `${outbound ? "가는 편" : "오는 편"} · ${segment.flight_number}`,
    time: segment.departure_time,
    time_label: outbound ? "출국" : "귀국",
    subtitle: [segment.airline_name, arrival].filter(Boolean).join(" · "),
    stops: [
      airportStop({ code: segment.departure_airport_code, name: segment.departure_airport_name || airportName(segment.departure_airport_code) }, "출발"),
      airportStop({ code: segment.arrival_airport_code, name: segment.arrival_airport_name || airportName(segment.arrival_airport_code) }, "도착"),
    ],
  };
};

export function initialCards(trip: Trip): ItineraryCardInput[] {
  // 비행 구간이 있으면(예약 정보로 만든 여행) 구간마다 카드를 만들고, flight_info 요약 카드는 만들지 않는다.
  const segments = trip.flight_segments ?? [];
  const flight = segments.length > 0 ? null : trip.flight_info;
  const departureDate = flight?.departure_at?.slice(0, 10) || trip.start_date;
  // 오는 편은 출발 일시를 알면 출발 기준으로 놓고, 모르면(도착 일시만 등록) 도착 기준으로 놓는다.
  const returnDeparture = flight?.return_departure_at?.slice(11, 16) ? flight.return_departure_at : null;
  const returnDate = (returnDeparture ?? flight?.return_arrival_at)?.slice(0, 10) || trip.end_date;
  const hotels = [...trip.hotels].sort((a, b) => a.check_in.localeCompare(b.check_in));
  const cards: ItineraryCardInput[] = [];

  tripDates(trip).forEach((day) => {
    hotels
      .filter((hotel) => hotel.check_out === day && hotel.check_in !== day)
      .forEach((hotel) => cards.push(hotelCard(hotel, day, "체크아웃")));

    segments
      .filter((segment) => segment.direction === "outbound" && segment.departure_date === day)
      .forEach((segment) => cards.push(segmentCard(segment)));

    if (flight && day === departureDate) {
      cards.push({
        day,
        kind: "flight",
        title: `가는 편${flight.flight_number ? ` · ${flight.flight_number}` : ""}`,
        time: flight.departure_at?.slice(11, 16) ?? "",
        time_label: "출국",
        subtitle: arrivalText(day, flight.arrival_at?.slice(0, 10) ?? null, flight.arrival_at?.slice(11, 16) ?? null),
        stops: [airportStop(flight.departure_airport, "출발"), airportStop(flight.arrival_airport, "도착")],
      });
    }

    hotels
      .filter((hotel) => hotel.check_in < day && hotel.check_out !== null && day < hotel.check_out)
      .forEach((hotel) => cards.push(hotelCard(hotel, day, "숙박")));

    hotels
      .filter((hotel) => hotel.check_in === day)
      .forEach((hotel) => cards.push(hotelCard(hotel, day, "체크인", hotel.nights ? `${hotel.nights}박` : "")));

    segments
      .filter((segment) => segment.direction === "return" && segment.departure_date === day)
      .forEach((segment) => cards.push(segmentCard(segment)));

    if (flight && day === returnDate && (flight.return_flight_number || flight.return_arrival_at)) {
      cards.push({
        day,
        kind: "flight",
        title: `오는 편${flight.return_flight_number ? ` · ${flight.return_flight_number}` : ""}`,
        time: (returnDeparture ?? flight.return_arrival_at)?.slice(11, 16) ?? "",
        time_label: "귀국",
        subtitle: returnDeparture
          ? arrivalText(day, flight.return_arrival_at?.slice(0, 10) ?? null, flight.return_arrival_at?.slice(11, 16) ?? null)
          : "",
        stops: [
          airportStop(flight.return_departure_airport, "출발"),
          airportStop(flight.return_arrival_airport, "도착"),
        ],
      });
    }
  });
  return cards;
}

/** 카드 안 위치의 키 (번호 조회용) */
export const stopKey = (itemId: number, stopIndex: number) => `${itemId}:${stopIndex}`;

/** 출발지(한국) 쪽 공항: 가는 편의 출발 공항, 오는 편의 도착 공항. 지도에는 여행지 안의 이동만 그린다. */
const isHomeAirport = (item: ItineraryItem, stopIndex: number) =>
  item.kind === "flight" &&
  ((item.time_label === "출국" && stopIndex === 0) ||
    (item.time_label === "귀국" && stopIndex === item.stops.length - 1));

/**
 * 저장된 카드 순서대로 1부터 번호를 매긴다(출발지 쪽 공항은 빼고 현지 공항부터). 번호는 일정 순서이므로 좌표가 없는
 * 위치(지도에서 찾지 못한 숙소 등)에도 매기고, 지도 핀(points)은 좌표가 있는 위치만 같은 번호로 만든다.
 * 카드 순서를 바꾸거나 지우면 목록과 지도 번호가 함께 바뀐다.
 */
export function numberStops(items: ItineraryItem[]): { points: RoutePoint[]; numbers: Map<string, number> } {
  const points: RoutePoint[] = [];
  const numbers = new Map<string, number>();
  items.forEach((item) =>
    item.stops.forEach((stop, stopIndex) => {
      if (isHomeAirport(item, stopIndex) || stop.label === UNKNOWN_AIRPORT) return;
      const order = numbers.size + 1;
      numbers.set(stopKey(item.id, stopIndex), order);
      if (stop.lat == null || stop.lng == null) return;
      points.push({ order, kind: pinKind(item, stop), label: stop.label, lat: stop.lat, lng: stop.lng });
    }),
  );
  return { points, numbers };
}

/** 그날 위치가 없을 때 지도에 보여줄 여행 도시들 */
export function cityPoints(trip: Trip): RoutePoint[] {
  return trip.destinations
    .map((dest) => findCityByCode(dest.city_code))
    .filter((city) => city !== undefined)
    .map((city, index) => ({ order: index + 1, kind: "city", label: city.city, lat: city.lat, lng: city.lng }));
}

/**
 * 숙소 하나의 카드(체크인·숙박·체크아웃)를 여행 기간 안의 날짜에 만든다. 기존 여행에 숙소 예약을 추가할 때 쓴다
 * (처음 여는 여행의 initialCards와 같은 모양).
 */
export function stayCards(hotel: Hotel, start: string, end: string): ItineraryCardInput[] {
  const cards: ItineraryCardInput[] = [];
  if (!hotel.check_out) return cards;
  for (let day = hotel.check_in; day <= hotel.check_out; day = toISODate(addDays(parseISODate(day), 1))) {
    if (day < start || day > end) continue;
    if (day === hotel.check_in) cards.push(hotelCard(hotel, day, "체크인", hotel.nights ? `${hotel.nights}박` : ""));
    else if (day === hotel.check_out) cards.push(hotelCard(hotel, day, "체크아웃"));
    else cards.push(hotelCard(hotel, day, "숙박"));
  }
  return cards;
}
