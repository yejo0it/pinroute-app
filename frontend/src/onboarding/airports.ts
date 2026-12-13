/**
 * 출국·귀국 공항 자동완성 검색. 국내 출발 공항과 여행지 도시의 주요 공항을 담는다.
 * 공항 목록은 src/data/airports.json에 있다. 원본은 backend/data/airports.json이고(백엔드도 예약 확인서의 공항 이름을
 * 코드로 바꿀 때 같은 규칙으로 쓴다), 공항을 추가할 때는 원본을 고친 뒤 python scripts/generate_airports.py로 만든다.
 * 목록에 있는 공항만 선택할 수 있다(직접 입력 불가).
 */

import airports from "../data/airports.json";

export interface AirportOption {
  /** 목록 안의 고유값 (터미널이 나뉘는 공항은 코드-터미널) */
  id: string;
  /** IATA 공항 코드 */
  code: string;
  name: string;
  /** 검색용 도시명 */
  city: string;
  /** 목록 묶음 (한국, 일본 ...) */
  region: string;
  /** 공항 위치(여행 상세 지도 핀용, 공항 부지 기준 근삿값) */
  lat: number;
  lng: number;
  /** 예약 확인서의 공항 이름으로 코드를 찾을 때 쓰는 별칭(영어·현지어·약칭). 긴 이름 안에 들어 있어도 찾는다(예: Narita, 成田). */
  aliases?: string[];
  /** 도시 이름처럼 같은 도시의 다른 공항과 헷갈릴 수 있는 별칭. 이 이름만 적혀 있을 때만 찾는다(예: Frankfurt). */
  exactAliases?: string[];
}

export const AIRPORTS: AirportOption[] = airports;

/** 저장된 공항(code·name)으로 목록의 공항 찾기. 같은 코드의 터미널은 이름으로 구분한다. */
export const findAirport = (code: string, name: string) =>
  AIRPORTS.find((item) => item.code === code && item.name === name) ??
  AIRPORTS.find((item) => item.code === code);

/** 입력한 이름과 정확히 일치하는 공항 (포커스를 떠날 때 확정용) */
export function findAirportByName(name: string): AirportOption | undefined {
  const trimmed = name.trim();
  return AIRPORTS.find((item) => item.name === trimmed);
}

/**
 * 공항명 · 도시명 · IATA 코드로 찾는다. 앞글자가 일치하는 항목을 먼저 보여준다.
 * ('인천' -> 인천공항 1·2터미널 / '도쿄' -> 나리타·하네다 / 'NRT' -> 나리타공항)
 */
export function searchAirports(query: string, limit = 6): AirportOption[] {
  const keyword = query.trim();
  if (!keyword) return [];

  const upper = keyword.toUpperCase();
  const prefix: AirportOption[] = [];
  const partial: AirportOption[] = [];
  for (const item of AIRPORTS) {
    if (item.name.startsWith(keyword) || item.city.startsWith(keyword) || item.code.startsWith(upper)) {
      prefix.push(item);
    } else if (item.name.includes(keyword) || item.city.includes(keyword)) {
      partial.push(item);
    }
  }
  return [...prefix, ...partial].slice(0, limit);
}

/* ------------------------------------------------------------------ 예약 확인서의 공항 이름 -> 공항 코드 */

// 다른 도시의 공항과 이름이 같아 자동으로 채우지 않는 이름(오클랜드: 뉴질랜드 AKL·미국 OAK)
const AMBIGUOUS_NAMES = ["오클랜드"];

// 이름에서 빼고 비교하는 말(공항·국제·터미널 등). 라틴 문자는 단어 단위, 한중일 문자는 글자열 단위로 뺀다.
const LATIN_STOPWORDS = new Set([
  "airport", "international", "intl", "int", "terminal", "aeropuerto", "aeroporto", "aeroport", "flughafen",
  "lufthavn", "flygplats", "lentoasema", "luchthaven", "havalimani", "lotnisko", "letiste", "repuloter",
]);
const CJK_STOPWORDS = /국제공항|여객터미널|터미널|공항|국제|国際空港|国际机场|國際機場|空港|机场|機場|国際|国际|國際|제\d|第\d/g;
const CJK = /[぀-ヿ㐀-鿿가-힯]/;

/** 비교용 라틴 문자열: 악센트·문장부호를 없애고 소문자 단어로(공항·국제 같은 말과 숫자·터미널 번호는 뺀다). */
function latinKey(text: string): string {
  return text
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/ı/g, "i") // 튀르키예어 점 없는 i(Havalimanı)
    .replace(/['’.]/g, "")
    .split(/[^\p{L}\p{N}]+/u)
    .filter((word) => word && !LATIN_STOPWORDS.has(word) && !/^(\d+|t\d)$/.test(word))
    .join(" ");
}

/** 비교용 한중일 문자열: 공백·문장부호·숫자와 '공항·국제·터미널' 같은 말을 뺀다. */
function cjkKey(text: string): string {
  return text.normalize("NFKC").replace(CJK_STOPWORDS, "").replace(/[^\p{L}]+/gu, "");
}

type Matcher = { code: string; key: string; cjk: boolean; contains: boolean };

const MATCHERS: Matcher[] = (() => {
  const blocked = new Set(AMBIGUOUS_NAMES.map(cjkKey));
  const make = (code: string, alias: string, contains: boolean): Matcher | null => {
    const cjk = CJK.test(alias);
    const key = cjk ? cjkKey(alias) : latinKey(alias);
    return key && !(cjk && blocked.has(key)) ? { code, key, cjk, contains } : null;
  };
  const list: (Matcher | null)[] = [];
  for (const item of AIRPORTS) {
    for (const alias of item.aliases ?? []) list.push(make(item.code, alias, true));
    for (const alias of item.exactAliases ?? []) list.push(make(item.code, alias, false));
    // 한국어 공항 이름('나리타공항' -> '나리타')은 그 이름만 적혀 있을 때 찾는다.
    list.push(make(item.code, item.name, false));
  }
  return list.filter((item): item is Matcher => item !== null);
})();

/**
 * 예약 확인서에 적힌 공항 이름(한국어·영어·현지어·약칭)으로 공항 목록에서 후보를 찾는다. 코드마다 한 개씩 돌려준다.
 * 이름에 목록의 IATA 코드가 '(NRT)'처럼 괄호 안에 적혀 있거나 이름이 코드뿐이면 그 공항을 고른다
 * (대문자로 적힌 이름의 'CAN THO'·'LAS PALMAS' 같은 단어를 코드로 오해하지 않도록 괄호 안만 본다).
 */
export function matchAirports(name: string | null | undefined): AirportOption[] {
  const text = (name ?? "").trim();
  if (!text) return [];
  const codes = new Set<string>();
  const written = /^[A-Z]{3}$/.test(text) ? [text] : [...text.matchAll(/\(\s*([A-Z]{3})\s*\)/g)].map((match) => match[1]);
  for (const code of written) if (AIRPORTS.some((item) => item.code === code)) codes.add(code);
  if (codes.size === 0) {
    const latin = ` ${latinKey(text)} `;
    const cjk = cjkKey(text);
    for (const matcher of MATCHERS) {
      const hit = matcher.cjk
        ? matcher.contains ? cjk.includes(matcher.key) : cjk === matcher.key
        : matcher.contains ? latin.includes(` ${matcher.key} `) : latin.trim() === matcher.key;
      if (hit) codes.add(matcher.code);
    }
  }
  return [...codes].map((code) => AIRPORTS.find((item) => item.code === code)!).filter(Boolean);
}

/** 공항 이름으로 코드를 하나로 특정할 수 있을 때만 그 코드(후보가 없거나 여러 개면 null — 사용자가 고른다). */
export function resolveAirportCode(name: string | null | undefined): string | null {
  const candidates = matchAirports(name);
  return candidates.length === 1 ? candidates[0].code : null;
}
