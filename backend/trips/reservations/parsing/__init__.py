"""
예약 확인서 텍스트의 규칙 기반 추출(AI 없이). 텍스트 PDF에서만 쓰고, 확실하지 않으면 AI 분석(extract)으로 넘긴다.

- parse(kind, text) -> ParseOutcome(document, reason). document가 있으면 AI 응답과 같은 모양의 예약 정보 원본이고,
  없으면 reason이 AI로 넘기는 이유(사유 코드, 문서 내용을 담지 않는다)다.
- 종류별 파서를 PARSERS에 등록한다. 지금은 항공권만 있고, 숙소는 파서를 추가하면 같은 흐름을 탄다.
- 파서가 예상하지 못한 오류를 내도 분석은 멈추지 않고 AI로 넘긴다(오류 종류만 기록한다).
"""

import logging
from typing import NamedTuple, Optional

from ..schemas import FLIGHT

logger = logging.getLogger(__name__)

NO_TEXT = "no_text"
UNSUPPORTED = "unsupported"
ERROR = "error"


class ParseOutcome(NamedTuple):
    document: Optional[dict]
    reason: Optional[str]


def _parsers():
    from . import flight

    return {FLIGHT: flight.parse}


def parse(kind, text):
    parser = _parsers().get(kind)
    if parser is None:
        return ParseOutcome(None, UNSUPPORTED)
    if not (text or "").strip():
        return ParseOutcome(None, NO_TEXT)
    try:
        return parser(text)
    except Exception as exc:  # noqa: BLE001 - 규칙 파싱 실패는 AI 분석으로 대신한다.
        logger.warning("reservation rule parsing failed kind=%s error=%s", kind, type(exc).__name__)
        return ParseOutcome(None, ERROR)
