"""backend/data/airports.json -> frontend/src/data/airports.json 생성.

공항 목록의 원본은 backend/data/airports.json 하나다. 백엔드는 예약 확인서의 공항 이름을 코드로 바꿀 때
이 파일을 직접 읽고(trips/reservations/parsing/airports.py), 프론트는 이 스크립트로 만든 같은 내용의 파일을 쓴다.
목록을 고친 뒤 다시 돌리면 된다. 검색 함수는 frontend/src/onboarding/airports.ts에 있다.

    python scripts/generate_airports.py           # 생성
    python scripts/generate_airports.py --check   # 생성 파일이 원본과 같은지 확인 (다르면 종료 코드 1)

표준 라이브러리만 사용하므로 Django 환경 없이 호스트에서 바로 실행할 수 있다.
"""

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "backend" / "data" / "airports.json"
OUT_PATH = ROOT / "frontend" / "src" / "data" / "airports.json"


def render() -> str:
    airports = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    # 한 줄에 한 공항 (diff를 읽기 쉽게)
    lines = ",\n".join("  " + json.dumps(airport, ensure_ascii=False) for airport in airports)
    return "[\n" + lines + "\n]\n"


def main() -> None:
    content = render()
    if "--check" in sys.argv:
        current = OUT_PATH.read_text(encoding="utf-8") if OUT_PATH.exists() else ""
        if current != content:
            print(f"{OUT_PATH.relative_to(ROOT)} is out of date. Run: python scripts/generate_airports.py")
            sys.exit(1)
        print("airports data is up to date")
        return
    with io.open(OUT_PATH, "w", encoding="utf-8", newline="\n") as file:
        file.write(content)
    count = len(json.loads(JSON_PATH.read_text(encoding="utf-8")))
    print(f"wrote {OUT_PATH.relative_to(ROOT)} ({count} airports)")


if __name__ == "__main__":
    main()
