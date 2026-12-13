# frontend/src/data — 프론트 참조 데이터

검색 함수와 타입은 `src/onboarding/*.ts`에 있고, 데이터는 이 폴더의 JSON에 있습니다.

| 파일 | 원본 | 수정 방법 | 쓰는 곳 |
|---|---|---|---|
| `cities.json` | `backend/data/cities.json` | 원본을 고친 뒤 `python scripts/generate_cities.py` (직접 수정 금지) | `onboarding/cities.ts` |
| `airlines.json` | `backend/data/airlines.csv`, `backend/data/airline_names_en.json` | 원본을 고친 뒤 `python scripts/generate_airlines.py` (직접 수정 금지) | `onboarding/airlines.ts` |
| `airports.json` | `backend/data/airports.json` | 원본을 고친 뒤 `python scripts/generate_airports.py` (직접 수정 금지) | `onboarding/airports.ts` |

한 줄에 한 항목으로 두어 데이터 변경 diff를 읽기 쉽게 합니다.

`airports.json`의 `aliases`·`exactAliases`는 예약 확인서의 공항 이름(영어·현지어·약칭)으로 공항 코드를 채울 때 씁니다.
`aliases`는 긴 이름 안에 들어 있어도 찾는 공항 고유 이름(예: `Narita`), `exactAliases`는 같은 도시의 다른 공항과 헷갈릴 수 있어
그 이름만 적혀 있을 때만 찾는 도시 이름(예: `Frankfurt`)입니다.
