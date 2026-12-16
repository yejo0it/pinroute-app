import axios, { isAxiosError } from "axios";
import { clearSession, getSession } from "../auth/session";
import type {
  AddFlightPayload,
  AddHotelStayPayload,
  AddPlacePayload,
  AiProposal,
  AiProposeResponse,
  AiRegistrationDraft,
  Airline,
  ChatTurn,
  ItineraryCardInput,
  ItineraryItem,
  ItineraryLeg,
  ItineraryResponse,
  PackingItem,
  PlaceKind,
  FlightBooking,
  HotelBooking,
  ReservationKind,
  ReservationResult,
  PlacePhotoInfo,
  ApiErrorData,
  AuthSession,
  AuthUser,
  CheckEmailResponse,
  CityWeather,
  ExchangeRatesResponse,
  Expense,
  ExpenseCurrencies,
  ExpensePayload,
  ExpensesResponse,
  Settlement,
  FindIdPayload,
  FindIdResponse,
  Hotel,
  HotelDetail,
  HotelPayload,
  HotelSearchParams,
  HotelSuggestion,
  InvitationAcceptResponse,
  LoginPayload,
  PasswordResetConfirmPayload,
  PasswordResetVerifyPayload,
  PasswordResetVerifyResponse,
  PhoneCodeResponse,
  PhoneVerifyResponse,
  SignupPayload,
  SocialLoginPayload,
  SocialProvider,
  Trip,
  TripColorKey,
  TripInvitation,
  TripMembers,
  TripPayload,
  TripFromReservationPayload,
  ReservationApplyPayload,
  ReservationAttachPayload,
  ReservationPreview,
  TripPhoto,
  TripSummary,
} from "../types/api";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL ?? "http://localhost:8003/api/v1",
  headers: { "Content-Type": "application/json" },
  timeout: 10000,
});

/**
 * 사용자 활동 표시. 클릭·키 입력·터치 직후 일정 시간 안에 나가는 요청에만 `X-User-Activity: 1`을 붙인다.
 * 서버는 이 헤더가 있는 요청만 '비활동 7일' 시간을 갱신하므로, 사용자가 만지지 않은 자동 새로고침·백그라운드 호출로는
 * 로그인이 계속 연장되지 않는다. 페이지가 새로고침돼도 이어지도록 sessionStorage에 마지막 조작 시각을 둔다.
 * (로그인 후 30일이 지나면 활동과 관계없이 만료되는 것은 서버가 판단한다.)
 */
const ACTIVITY_WINDOW_MS = 5 * 60 * 1000;
const ACTIVITY_STORAGE_KEY = "pinroute.lastInteraction";

const readLastInteraction = (): number => {
  try {
    return Number(sessionStorage.getItem(ACTIVITY_STORAGE_KEY)) || 0;
  } catch {
    return 0;
  }
};

let lastInteractionAt = readLastInteraction();

if (typeof window !== "undefined") {
  const markInteraction = () => {
    const now = Date.now();
    // 연속 입력마다 저장하지 않는다.
    if (now - lastInteractionAt < 1000) return;
    lastInteractionAt = now;
    try {
      sessionStorage.setItem(ACTIVITY_STORAGE_KEY, String(now));
    } catch {
      /* 저장할 수 없어도 메모리 값으로 동작한다. */
    }
  };
  (["pointerdown", "keydown", "touchstart"] as const).forEach((type) =>
    window.addEventListener(type, markInteraction, { capture: true, passive: true }),
  );
}

// 로그인한 경우 모든 요청에 API 토큰을 붙이고, 사용자가 방금 조작했다면 활동 표시를 더한다.
api.interceptors.request.use((config) => {
  const token = getSession()?.token;
  if (token) config.headers.Authorization = `Token ${token}`;
  if (token && Date.now() - lastInteractionAt < ACTIVITY_WINDOW_MS) config.headers["X-User-Activity"] = "1";
  return config;
});

// 토큰이 만료(비활동 7일·로그인 후 30일)·삭제되어 401이 오면 저장된 세션을 비운다. 그러면 로그인 화면으로 이동한다.
api.interceptors.response.use(undefined, (error: unknown) => {
  if (isAxiosError(error) && error.response?.status === 401 && getSession()) clearSession();
  return Promise.reject(error);
});

/** 항공사 목록 조회 */
export const getAirlines = () => api.get<Airline[]>("/airlines/").then((res) => res.data);

/** 로그인한 회원의 여행 목록 (페이지 없이 전체) */
export const listTrips = () => api.get<Trip[]>("/trips/").then((res) => res.data);

/** 여행 하나 (내 여행만) */
export const getTrip = (tripId: number) => api.get<Trip>(`/trips/${tripId}/`).then((res) => res.data);

/** 여행 삭제 (숙소도 함께 삭제된다) */
export const deleteTrip = (tripId: number) => api.delete<void>(`/trips/${tripId}/`);

/** 여행 캘린더 색 변경. 빈 문자열이면 자동 색상 */
export const updateTripColor = (tripId: number, color: TripColorKey | "") =>
  api.patch<Trip>(`/trips/${tripId}/`, { color }).then((res) => res.data);

/** 온보딩 Step 1~3을 한 번에 저장 (hotels 포함 가능) */
export const createTrip = (payload: TripPayload) =>
  api.post<Trip>("/trips/", payload).then((res) => res.data);

/** 단계별 저장이 필요할 때: Step 3만 따로 저장 */
export const createHotel = (tripId: number, payload: HotelPayload) =>
  api.post<Hotel>(`/trips/${tripId}/hotels/`, payload).then((res) => res.data);

/**
 * 숙소 자동완성 (Google Places). sessionToken은 숙소 입력 세션마다 만든 UUID로,
 * 같은 토큰으로 getHotelDetails를 호출하면 세션이 끝나 자동완성 요청이 과금되지 않는다.
 */
export const searchHotels = ({ input, sessionToken, city, cityCode }: HotelSearchParams) =>
  api
    .get<HotelSuggestion[]>("/places/hotels/", {
      params: { input, session_token: sessionToken, city, city_code: cityCode },
    })
    .then((res) => res.data);

/** 선택한 숙소의 주소·좌표 */
export const getHotelDetails = (placeId: string, sessionToken: string) =>
  api
    .get<HotelDetail>(`/places/hotels/${encodeURIComponent(placeId)}/`, {
      params: { session_token: sessionToken },
    })
    .then((res) => res.data);

/** 여행지 현재 날씨 + 일별 예보 (Open-Meteo, 서버 30분 캐시) */
export const getWeather = (cityCode: string) =>
  api
    .get<CityWeather>("/travel-info/weather/", { params: { city_code: cityCode } })
    .then((res) => res.data);

/** 여행 도시들의 현지 통화 환율 (원화 기준, 하루 1회 갱신) */
export const getExchangeRates = (cityCodes: string[]) =>
  api
    .get<ExchangeRatesResponse>("/travel-info/exchange-rates/", {
      params: { city_codes: cityCodes.join(",") },
    })
    .then((res) => res.data);

/* ------------------------------------------------------------------ *
 * 여행 상세 일정 · 체크리스트 · 짐싸기 노트 · AI
 * ------------------------------------------------------------------ */

export const getItinerary = (tripId: number) =>
  api.get<ItineraryResponse>(`/trips/${tripId}/itinerary/`).then((res) => res.data);

/** 처음 열 때 항공편·숙소 카드를 한 번 저장한다 (이미 저장했으면 그대로 돌려준다) */
export const initItinerary = (tripId: number, items: ItineraryCardInput[]) =>
  api.post<ItineraryResponse>(`/trips/${tripId}/itinerary/init/`, { items }).then((res) => res.data);

/** 장소·항공편 직접 추가 (서버가 거리 기준으로 자리를 정한다) */
/** 숙소를 숙박 기간과 함께 등록하면 요약 카드도 바뀌므로 바뀐 여행(trip)을 함께 돌려준다. */
export const addItineraryPlace = (tripId: number, payload: AddPlacePayload | AddFlightPayload | AddHotelStayPayload) =>
  api.post<ItineraryResponse & { trip?: Trip }>(`/trips/${tripId}/itinerary/`, payload).then((res) => res.data);

/**
 * 그날 일정 카드 사이의 이동 구간(도보·대중교통·택시). 두 번째 카드부터 '직전 카드 -> 이 카드'.
 * 지원 지역 밖이거나 이동 시간 계산을 쓸 수 없으면 빈 목록이다. 서버가 Google Routes·NAVITIME에서 가져와 잠깐 캐시한다.
 */
export const getDayLegs = (tripId: number, day: string) =>
  api.get<ItineraryLeg[]>(`/trips/${tripId}/days/${day}/legs/`).then((res) => res.data);

/** 펼친 일본 이동 구간 하나의 대중교통 상세 경로(조회하지 못하면 자동차·도보 정보와 Google 지도 링크) */
export const loadTransitLeg = (tripId: number, day: string, fromItemId: number, toItemId: number) =>
  api
    .post<ItineraryLeg>(`/trips/${tripId}/days/${day}/legs/transit/`, { from_item_id: fromItemId, to_item_id: toItemId })
    .then((res) => res.data);

export const reorderItinerary = (tripId: number, day: string, ids: number[]) =>
  api.post<ItineraryResponse>(`/trips/${tripId}/itinerary/reorder/`, { day, ids }).then((res) => res.data);

/**
 * 일정 카드 수정. time은 "HH:MM" 또는 null(시간 미정).
 * place_id(+session_token)를 주면 장소를 다시 검색해 고른 것으로 보고 이름·주소·전화·영업시간을 바꾼다.
 */
export const updateItineraryItem = (
  itemId: number,
  payload: { time?: string | null; place_id?: string; session_token?: string },
) =>
  api.patch<ItineraryItem>(`/itinerary-items/${itemId}/`, payload).then((res) => res.data);

/**
 * 등록 숙소 수정(숙소명·주소, 장소 다시 검색, 도착 예정 시간=체크인 카드 시간).
 * 경로의 숙소 카드도 같은 자리에서 바뀌므로 일정과 바뀐 여행을 함께 돌려준다.
 */
export const updateTripHotel = (
  tripId: number,
  hotelId: number,
  payload: { name?: string; address?: string; place_id?: string; session_token?: string; arrival_time?: string | null },
) =>
  api.patch<ItineraryResponse & { trip: Trip }>(`/trips/${tripId}/hotels/${hotelId}/`, payload).then((res) => res.data);

/**
 * 일정 카드 삭제. 여행 등록 정보에서 만든 항공·숙소 카드를 지우면 서버가 등록 정보도 맞추고
 * 바뀐 여행과 함께 지운 카드 id들을 돌려준다(그 밖에는 null).
 * 숙소 체크인·체크아웃 카드는 그 숙소의 다른 카드까지 지워진다.
 */
export const deleteItineraryItem = (itemId: number) =>
  api
    .delete<{ trip: Trip; removed_ids: number[] } | "">(`/itinerary-items/${itemId}/`)
    .then((res) => (res.data && typeof res.data === "object" ? res.data : null));

/** 일행 목록·최대 인원·지금 쓸 수 있는 초대 링크 */
export const getTripMembers = (tripId: number) =>
  api.get<TripMembers>(`/trips/${tripId}/members/`).then((res) => res.data);

/** 초대 링크 만들기 (만든 회원만). 쓸 수 있는 링크가 있으면 그대로, regenerate면 새 링크(이전 링크는 바로 만료) */
export const createTripInvitation = (tripId: number, regenerate = false) =>
  api.post<TripInvitation>(`/trips/${tripId}/invitations/`, { regenerate }).then((res) => res.data);

/** 여행 일정 PDF 내려받기. 파일 이름은 서버가 정한다(Content-Disposition). */
export async function downloadTripPdf(tripId: number): Promise<void> {
  const res = await api.get<Blob>(`/trips/${tripId}/export/pdf/`, { responseType: "blob", timeout: 30000 }).catch(
    async (error: unknown) => {
      // 오류 응답도 Blob으로 오므로 JSON으로 바꿔 toErrorMessage가 읽을 수 있게 한다.
      const data = isAxiosError(error) ? error.response?.data : undefined;
      if (isAxiosError(error) && error.response && data instanceof Blob) {
        try {
          error.response.data = JSON.parse(await data.text());
        } catch {
          error.response.data = undefined;
        }
      }
      throw error;
    },
  );
  const header = String(res.headers["content-disposition"] ?? "");
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  const filename = encoded ? decodeURIComponent(encoded) : `trip-${tripId}-itinerary.pdf`;
  const url = URL.createObjectURL(res.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** 일행 내보내기(만든 회원) 또는 나가기(내 id) */
export const removeTripMember = (tripId: number, userId: number) =>
  api.delete<void>(`/trips/${tripId}/members/${userId}/`);

/** 초대 링크로 일행이 되기 */
export const acceptTripInvitation = (token: string) =>
  api
    .post<InvitationAcceptResponse>(`/trips/invitations/${encodeURIComponent(token)}/accept/`)
    .then((res) => res.data);

/** 짐싸기 노트 준비물 (처음 열면 서버가 기본 준비물을 넣어 돌려준다) */
export const getPackingItems = (tripId: number) =>
  api.get<{ items: PackingItem[] }>(`/trips/${tripId}/packing-note/`).then((res) => res.data.items);

export const addPackingItem = (tripId: number, payload: Pick<PackingItem, "category" | "text">) =>
  api.post<PackingItem>(`/trips/${tripId}/packing-note/`, payload).then((res) => res.data);

export const updatePackingItem = (packingId: number, payload: { done: boolean }) =>
  api.patch<PackingItem>(`/packing-items/${packingId}/`, payload).then((res) => res.data);

export const deletePackingItem = (packingId: number) => api.delete<void>(`/packing-items/${packingId}/`);

/** 여행 경비: 예산·총지출·남은 예산·분류별 합계와 지출 목록 */
export const getExpenses = (tripId: number) =>
  api.get<ExpensesResponse>(`/trips/${tripId}/expenses/`).then((res) => res.data);

/** 지출 입력에서 고를 통화와 지금 환율. 환율 서비스 오류면 실패한다(원화 입력은 그대로 가능). */
export const getExpenseCurrencies = (tripId: number) =>
  api.get<ExpenseCurrencies>(`/trips/${tripId}/expense-currencies/`).then((res) => res.data);

/** 결제자·분담 인원을 정한 지출 기준의 사용자별 정산과 송금 안내 */
export const getSettlement = (tripId: number) =>
  api.get<Settlement>(`/trips/${tripId}/settlement/`).then((res) => res.data);

export const addExpense = (tripId: number, payload: ExpensePayload) =>
  api.post<Expense>(`/trips/${tripId}/expenses/`, payload).then((res) => res.data);

export const updateExpense = (expenseId: number, payload: Partial<ExpensePayload>) =>
  api.patch<Expense>(`/expenses/${expenseId}/`, payload).then((res) => res.data);

export const deleteExpense = (expenseId: number) => api.delete<void>(`/expenses/${expenseId}/`);

/** 총예산 설정·수정. null이면 예산을 지운다. */
export const setBudget = (tripId: number, amountKrw: number | null) =>
  api.put<{ budget_krw: number | null }>(`/trips/${tripId}/budget/`, { amount_krw: amountKrw }).then((res) => res.data);

/** 여행 요약: 한 줄 메모와 사진 목록 */
export const getTripSummary = (tripId: number) =>
  api.get<TripSummary>(`/trips/${tripId}/summary/`).then((res) => res.data);

/** 한 줄 메모 저장(비우면 지운다) */
export const saveTripMemo = (tripId: number, memo: string) =>
  api.put<TripSummary>(`/trips/${tripId}/summary/`, { memo }).then((res) => res.data);

const photoForm = (file: File) => {
  const form = new FormData();
  form.append("image", file);
  return form;
};
const MULTIPART = { headers: { "Content-Type": "multipart/form-data" } };

export const uploadTripPhoto = (tripId: number, file: File) =>
  api.post<TripPhoto>(`/trips/${tripId}/photos/`, photoForm(file), MULTIPART).then((res) => res.data);

/** 사진 교체: 같은 자리·순서를 유지한다. */
export const replaceTripPhoto = (tripId: number, photoId: number, file: File) =>
  api.put<TripPhoto>(`/trips/${tripId}/photos/${photoId}/`, photoForm(file), MULTIPART).then((res) => res.data);

export const deleteTripPhoto = (tripId: number, photoId: number) =>
  api.delete<void>(`/trips/${tripId}/photos/${photoId}/`);

/** 사진 파일. 공개 주소가 없어 로그인 토큰으로 받아 미리보기용 Blob으로 쓴다. */
export const getTripPhotoBlob = (url: string) => api.get<Blob>(url, { responseType: "blob" }).then((res) => res.data);

/** 여행 경로 장소의 Google 대표 사진 주소와 작성자. 사진이 없거나 상한·오류여도 성공으로 응답한다(photo_uri가 null). */
export const getPlacePhoto = (placeId: string) =>
  api.get<PlacePhotoInfo>("/places/photo/", { params: { place_id: placeId } }).then((res) => res.data);

/**
 * 예약 확인서(PDF·이미지) 분석. 저장하지 않고 추출·검증한 예약 정보만 돌려준다. signal로 취소할 수 있다.
 * 이미지 여러 장은 배열로 넘기면 한 번에 분석한다(서버가 하나의 예약 정보로 합친다).
 */
export const analyzeReservation = (kind: ReservationKind, file: File | File[], signal?: AbortSignal) => {
  const form = new FormData();
  form.append("type", kind);
  const list = Array.isArray(file) ? file : [file];
  if (list.length === 1) form.append("file", list[0]);
  else list.forEach((item) => form.append("files", item));
  return api
    .post<ReservationResult>("/reservations/analyze/", form, {
      headers: { "Content-Type": "multipart/form-data" },
      signal,
      timeout: 120_000, // 문서 분석은 수십 초 걸릴 수 있다.
    })
    .then((res) => res.data);
};

/** 예약 확인서 기능을 쓸 수 있는지(꺼져 있으면 '예약 정보로 만들기'를 보이지 않는다) */
/** 여행 지원 범위(국내 여행 지원 여부). 서버 설정 하나로 화면과 API가 같은 기준을 쓴다. */
export const getTravelConfig = () =>
  api.get<{ domestic_travel_enabled: boolean }>("/travel-config/").then((res) => res.data);

export const getReservationConfig = () =>
  api.get<{ enabled: boolean }>("/reservations/config/").then((res) => res.data);

/** 확인한 예약 정보로 여행 만들기(여행·비행 구간·숙소를 한 번에 저장). 같은 request_id면 처음 만든 여행을 돌려준다. */
export const createTripFromReservations = (payload: TripFromReservationPayload) =>
  api.post<Trip>("/trips/from-reservations/", payload).then((res) => res.data);

/** 기존 여행에 예약 정보를 넣으면 무엇이 바뀌는지(저장하지 않음) */
export const previewTripReservation = (tripId: number, payload: ReservationAttachPayload) =>
  api.post<ReservationPreview>(`/trips/${tripId}/reservations/preview/`, payload).then((res) => res.data);

/** 예약 정보를 저장하고 승인한 변경만 경로에 반영한다. 바뀐 여행과 일정을 돌려준다. */
export const applyTripReservation = (tripId: number, payload: ReservationApplyPayload) =>
  api.post<ItineraryResponse & { trip: Trip }>(`/trips/${tripId}/reservations/apply/`, payload).then((res) => res.data);

/** 예약 항공 구간 하나와 그 경로 카드를 지운다. */
export const deleteFlightSegment = (tripId: number, order: number) =>
  api.delete<ItineraryResponse & { trip: Trip }>(`/trips/${tripId}/flight-segments/${order}/`).then((res) => res.data);

/** 사용자가 고친 예약 정보를 같은 규칙으로 검증한다(AI를 부르지 않는다). */
export const validateReservation = (kind: ReservationKind, document: FlightBooking | HotelBooking) =>
  api.post<ReservationResult>("/reservations/validate/", { type: kind, document }).then((res) => res.data);

/** 일정 장소 자동완성 (유형별) */
export const searchPlaces = (params: { input: string; sessionToken: string; cityCode?: string; kind?: PlaceKind }) =>
  api
    .get<HotelSuggestion[]>("/places/search/", {
      params: { input: params.input, session_token: params.sessionToken, city_code: params.cityCode, kind: params.kind },
    })
    .then((res) => res.data);

/** AI와 함께 만들기: 대화 -> 일정 변경 제안과 미리보기 (AI 응답이라 오래 걸릴 수 있다) */
/** draft: 같은 대화에서 아직 적용하지 않은 항공·숙소 제안 (다음 제안이 그 위에 이어서 고친다) */
export const proposeAiPlan = (tripId: number, messages: ChatTurn[], draft?: AiRegistrationDraft) =>
  api
    .post<AiProposeResponse>(`/trips/${tripId}/ai/propose/`, { messages, draft }, { timeout: 120_000 })
    .then((res) => res.data);

/** 적용 결과: 바뀐 일정 + (항공·숙소가 바뀌었을 수 있으므로) 여행 */
export const applyAiPlan = (tripId: number, proposal: AiProposal) =>
  api
    .post<ItineraryResponse & { trip: Trip }>(`/trips/${tripId}/ai/apply/`, { proposal })
    .then((res) => res.data);

/* ------------------------------------------------------------------ *
 * 회원 (로그인 · 가입)
 * 로그인·가입·소셜 로그인은 모두 { token, user }를 돌려준다.
 * ------------------------------------------------------------------ */

export const login = (payload: LoginPayload) =>
  api.post<AuthSession>("/auth/login/", payload).then((res) => res.data);

export const signup = (payload: SignupPayload) =>
  api.post<AuthSession>("/auth/signup/", payload).then((res) => res.data);

/** 가입 가능한 이메일인지 -> { available } */
export const checkEmail = (email: string) =>
  api.post<CheckEmailResponse>("/auth/check-email/", { email }).then((res) => res.data);

/** 인증번호 발송 -> { expires_in, debug_code? } (debug_code는 개발 서버에서만) */
export const requestPhoneCode = (phone: string) =>
  api.post<PhoneCodeResponse>("/auth/phone/request/", { phone }).then((res) => res.data);

/** 인증번호 확인 -> { verification_token } */
export const verifyPhoneCode = (phone: string, code: string) =>
  api
    .post<PhoneVerifyResponse>("/auth/phone/verify/", { phone, code })
    .then((res) => res.data);

/** 저장된 토큰이 아직 유효한지 확인하고 회원 정보를 받는다 (만료·폐기 시 401) */
export const getMe = () => api.get<AuthUser>("/auth/me/").then((res) => res.data);

/** 닉네임 변경 */
export const updateNickname = (name: string) => api.patch<AuthUser>("/auth/me/", { name }).then((res) => res.data);

/** 프로필 사진 변경 (서버가 정사각형으로 잘라 저장한다) */
export const uploadAvatar = (file: File) => {
  const form = new FormData();
  form.append("avatar", file);
  return api
    .post<AuthUser>("/auth/me/avatar/", form, { headers: { "Content-Type": "multipart/form-data" } })
    .then((res) => res.data);
};

/** 회원 탈퇴. 만든 여행과 회원 정보·로그인이 모두 지워진다. */
export const deleteAccount = () => api.delete<void>("/auth/me/");

/** 프로필 사진 삭제 (기본 아바타로 돌아간다) */
export const deleteAvatar = () => api.delete<AuthUser>("/auth/me/avatar/").then((res) => res.data);

/** 이메일 변경 1단계: 현재 비밀번호 확인 -> { password_ticket } (10분) */
export const checkEmailChangePassword = (password: string) =>
  api.post<{ password_ticket: string }>("/auth/me/email/password/", { password }).then((res) => res.data);

/** 이메일 변경 2단계: 새 이메일로 '변경 이메일 인증하기' 메일 발송 (debug_link는 개발 서버에서만) */
export const requestEmailChange = (email: string, passwordTicket: string) =>
  api
    .post<{ email: string; expires_in: number; debug_link?: string }>("/auth/me/email/", {
      email,
      password_ticket: passwordTicket,
    })
    .then((res) => res.data);

/** 변경 대기 중인 이메일로 인증 메일 다시 보내기 */
export const resendEmailChange = () =>
  api
    .post<{ email: string; expires_in: number; debug_link?: string }>("/auth/me/email/resend/")
    .then((res) => res.data);

/** 이메일 변경 취소 (이미 보낸 인증 링크도 쓸 수 없게 된다) */
export const cancelEmailChange = () => api.delete<void>("/auth/me/email/");

/** 이메일 변경 3단계: 메일 링크(/mypage?email_token=)로 들어오면 변경을 마친다. */
export const confirmEmailChange = (emailToken: string) =>
  api.post<AuthUser>("/auth/me/email/confirm/", { email_token: emailToken }).then((res) => res.data);

/** 비밀번호 변경 (가입과 같은 규칙, 현재 비밀번호와 같으면 거절). 성공하면 모든 로그인이 해제된다. */
export const changePassword = (payload: { current_password: string; password: string; password_confirm: string }) =>
  api.post<void>("/auth/me/password/", payload);

/** 마이페이지 계정 연동: 인가 코드로 소셜 계정을 지금 계정에 연결 */
export const linkSocialAccount = (provider: SocialProvider, payload: SocialLoginPayload) =>
  api.post<AuthUser>(`/auth/me/social/${provider}/`, payload).then((res) => res.data);

/** 마이페이지 계정 연동: 연결 해제 */
export const unlinkSocialAccount = (provider: SocialProvider) =>
  api.delete<AuthUser>(`/auth/me/social/${provider}/`).then((res) => res.data);

/** 휴대폰 번호 변경. phone/verify에서 받은 토큰을 함께 보낸다. */
export const changePhone = (phone: string, phoneVerificationToken: string) =>
  api
    .post<AuthUser>("/auth/me/phone/", { phone, phone_verification_token: phoneVerificationToken })
    .then((res) => res.data);

/**
 * 서버가 준 업로드 파일 경로(`/media/...`)를 API 서버 기준 전체 주소로 바꾼다.
 * API 주소는 절대 주소(개발: http://localhost:8003/api/v1)이거나 상대 주소(운영: /api/v1, 같은 주소에서 서빙)일 수 있어,
 * 현재 페이지 주소를 기준으로 먼저 풀어 쓴다. 잘못된 값이나 API 서버가 아닌 다른 출처의 주소는 쓰지 않는다(null).
 */
export const mediaUrl = (path: string | null | undefined) => {
  if (!path) return null;
  try {
    const base = new URL(api.defaults.baseURL ?? "/", window.location.origin);
    const url = new URL(path, base);
    return url.origin === base.origin ? url.toString() : null;
  } catch {
    return null;
  }
};

/** 서버의 API 토큰 폐기 (useLogout에서 세션 삭제와 함께 쓴다) */
export const logout = () => api.post<void>("/auth/logout/");

/** 휴대폰 인증 후 가입한 이메일 찾기 -> { emails } */
export const findId = (payload: FindIdPayload) =>
  api.post<FindIdResponse>("/auth/find-id/", payload).then((res) => res.data);

/** 이메일 + 휴대폰 인증 확인 -> { reset_token } (15분, 1회용) */
export const verifyPasswordReset = (payload: PasswordResetVerifyPayload) =>
  api
    .post<PasswordResetVerifyResponse>("/auth/password-reset/verify/", payload)
    .then((res) => res.data);

/** 새 비밀번호 저장 */
export const confirmPasswordReset = (payload: PasswordResetConfirmPayload) =>
  api.post<void>("/auth/password-reset/confirm/", payload);

/** 소셜 로그인. kakao: { code, redirect_uri } / naver: { code, state } */
export const socialLogin = (provider: SocialProvider, payload: SocialLoginPayload) =>
  api.post<AuthSession>(`/auth/${provider}/`, payload).then((res) => res.data);

/** 요청 실패 응답의 본문. 응답이 없는 네트워크 오류 등은 undefined. */
export function errorDataOf(error: unknown): ApiErrorData | undefined {
  return isAxiosError<ApiErrorData>(error) ? error.response?.data : undefined;
}

/** DRF의 필드 에러({field: [msg]})를 사람이 읽을 수 있는 문자열로 변환 */
export function toErrorMessage(error: unknown): string {
  const data = errorDataOf(error);
  if (!data) return "네트워크 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.";
  if (typeof data === "string") return data;

  const flatten = (value: unknown): string => {
    if (Array.isArray(value)) return value.map(flatten).join(" ");
    if (value && typeof value === "object") return Object.values(value).map(flatten).join(" ");
    return String(value);
  };
  return flatten(data) || "요청을 처리하지 못했습니다.";
}

export default api;
