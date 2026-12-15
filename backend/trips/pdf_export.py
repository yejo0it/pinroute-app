"""
여행 일정 PDF(ReportLab, BSD).

- 내용은 trips.export_snapshot.itinerary_snapshot(허용한 필드만)을 그대로 쓴다. 외부 API·AI를 부르지 않는다.
- 글꼴: 한국어·영어·가나는 나눔고딕, 나눔고딕에 없는 글자(일본식 한자 등)는 IPA고딕으로 글자 단위로 바꿔 찍는다.
  두 글꼴 모두 무료(SIL OFL·IPA 라이선스)이며 백엔드 이미지에 들어 있다(Dockerfile). PDF에는 실제로 쓴 글자만 넣는다.
- 일정이 길면 표가 행 단위로 다음 쪽으로 넘어가고, 날짜 제목은 첫 행과 같은 쪽에 둔다.
"""

from datetime import date
from functools import lru_cache
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SERVICE_NAME = "트립, 트립!"

FONT_FILES = {
    "Nanum": "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "Nanum-Bold": "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "IPAGothic": "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
}
FALLBACK_FONT = "IPAGothic"

INDIGO = colors.HexColor("#4F46E5")
INDIGO_LIGHT = colors.HexColor("#C7D2FE")
INDIGO_BG = colors.HexColor("#EEF2FF")
SLATE_900 = colors.HexColor("#0F172A")
SLATE_500 = colors.HexColor("#64748B")
SLATE_200 = colors.HexColor("#E2E8F0")
SLATE_50 = colors.HexColor("#F8FAFC")

WEEKDAYS = "월화수목금토일"


class PdfFontsUnavailable(RuntimeError):
    """PDF 글꼴 파일이 없다(이미지를 다시 빌드해야 한다)."""


@lru_cache(maxsize=1)
def _fonts() -> dict:
    """글꼴을 한 번만 등록하고, 글꼴별로 찍을 수 있는 글자(cmap)를 돌려준다."""
    cmaps = {}
    for name, path in FONT_FILES.items():
        try:
            font = TTFont(name, path)
        except OSError as error:
            raise PdfFontsUnavailable(name) from error
        pdfmetrics.registerFont(font)
        cmaps[name] = font.face.charToGlyph
    return cmaps


def _text(value: str, bold: bool = False) -> str:
    """Paragraph 마크업: 기본 글꼴에 없는 글자는 대체 글꼴로 찍는다(특수문자는 이스케이프)."""
    cmaps = _fonts()
    primary = "Nanum-Bold" if bold else "Nanum"
    runs: list[list] = []
    for char in value or "":
        code = ord(char)
        font = primary if code in cmaps[primary] or char.isspace() or code not in cmaps[FALLBACK_FONT] else FALLBACK_FONT
        if runs and runs[-1][0] == font:
            runs[-1][1] += char
        else:
            runs.append([font, char])
    # 단락 기본 글꼴과 상관없이 굵기·대체 글꼴이 지켜지도록 묶음마다 글꼴 이름을 적는다.
    return "".join(f'<font name="{font}">{escape(text)}</font>' for font, text in runs)


def _style(name, size, color=SLATE_900, bold=False, leading=None, space_after=0):
    return ParagraphStyle(
        name,
        fontName="Nanum-Bold" if bold else "Nanum",
        fontSize=size,
        leading=leading or size * 1.45,
        textColor=color,
        alignment=TA_LEFT,
        spaceAfter=space_after,
        wordWrap="CJK",  # 한·중·일 글자 사이에서도 줄을 바꾼다
    )


def _date_label(value: str, with_year: bool = False) -> str:
    day = date.fromisoformat(value)
    head = f"{day.year}년 " if with_year else ""
    return f"{head}{day.month}월 {day.day}일 ({WEEKDAYS[day.weekday()]})"


def _logo() -> Table:
    """앱 아이콘과 같은 'TRIP / TRIP' 인디고 타일 + 서비스 이름."""
    size = 12 * mm
    tile = Drawing(size, size)
    tile.add(Rect(0, 0, size, size, rx=size * 0.268, ry=size * 0.268, fillColor=INDIGO, strokeColor=None))
    for text, y, color in (("TRIP", size * 0.56, colors.white), ("TRIP", size * 0.2, INDIGO_LIGHT)):
        tile.add(String(size / 2, y, text, fontName="Helvetica-Bold", fontSize=size * 0.3, fillColor=color, textAnchor="middle"))
    name = Paragraph(
        f'{_text("트립, ", bold=True)}<font color="#4F46E5">{_text("트립!", bold=True)}</font>',
        _style("brand", 15, bold=True),
    )
    table = Table([[tile, name]], colWidths=[size + 3 * mm, None], hAlign="LEFT")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def _time_text(item: dict) -> str:
    parts = [part for part in (item["time"], item["time_label"]) if part]
    if not parts and item["expected_arrival"]:
        return f"예상 {item['expected_arrival']}"
    return " ".join(parts) or "-"


def _hotel_table(hotels: list, width: float) -> Table:
    small = _style("hotel-small", 8.5, SLATE_500)
    body = _style("hotel-body", 9.5)
    head = _style("hotel-head", 8.5, SLATE_500, bold=True)
    rows = [[Paragraph(_text("숙소"), head), Paragraph(_text("체크인"), head), Paragraph(_text("체크아웃"), head)]]
    for hotel in hotels:
        name = _text(hotel["name"], bold=True)
        if hotel["address"]:
            name += f'<br/><font size="8.5" color="#64748B">{_text(hotel["address"])}</font>'
        check_in = _date_label(hotel["check_in"]) + (f" {hotel['check_in_time']}" if hotel["check_in_time"] else "")
        check_out = (
            _date_label(hotel["check_out"]) + (f" {hotel['check_out_time']}" if hotel["check_out_time"] else "")
            if hotel["check_out"]
            else "-"
        )
        rows.append([Paragraph(name, body), Paragraph(_text(check_in), small), Paragraph(_text(check_out), small)])
    table = Table(rows, colWidths=[width * 0.5, width * 0.25, width * 0.25], repeatRows=1)
    table.setStyle(_table_style())
    return table


def _table_style() -> TableStyle:
    return TableStyle(
        [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, SLATE_200),
            ("BACKGROUND", (0, 0), (-1, 0), SLATE_50),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
    )


def _day_block(index: int, day: dict, width: float) -> list:
    heading = Paragraph(
        f'<font color="#4F46E5">{_text(f"{index}일차", bold=True)}</font>  {_text(_date_label(day["date"]), bold=True)}',
        _style(f"day-{index}", 12, bold=True),
    )
    if not day["items"]:
        return [KeepTogether([heading, Spacer(1, 2 * mm), Paragraph(_text("등록된 일정이 없어요."), _style("empty", 9.5, SLATE_500))])]

    head = _style("day-head", 8.5, SLATE_500, bold=True)
    body = _style("day-body", 9.5)
    small = _style("day-small", 9, SLATE_500)
    rows = [[Paragraph(_text("순서"), head), Paragraph(_text("시간"), head), Paragraph(_text("일정"), head)]]
    for item in day["items"]:
        title = _text(item["title"], bold=True)
        meta = " · ".join(part for part in (item["kind_label"], item["subtitle"]) if part)
        if meta:
            title += f'  <font size="8.5" color="#64748B">{_text(meta)}</font>'
        if item["address"]:
            title += f'<br/><font size="8.5" color="#64748B">{_text(item["address"])}</font>'
        rows.append(
            [Paragraph(_text(str(item["order"])), small), Paragraph(_text(_time_text(item)), small), Paragraph(title, body)]
        )
    table = Table(rows, colWidths=[12 * mm, 24 * mm, width - 36 * mm], repeatRows=1)
    table.setStyle(_table_style())
    # 날짜 제목이 쪽 끝에 홀로 남지 않도록 제목과 표를 이어 둔다(표가 길면 행 단위로 다음 쪽으로 넘어간다).
    heading.keepWithNext = True
    return [heading, Spacer(1, 2 * mm), table]


def build_itinerary_pdf(snapshot: dict) -> bytes:
    _fonts()
    buffer = BytesIO()
    margin = 16 * mm
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin + 4 * mm,
        title=f"{snapshot['title']} 일정",
        author=SERVICE_NAME,
        creator=SERVICE_NAME,
        producer=SERVICE_NAME,
        subject="여행 일정",
    )
    width = doc.width
    generated = timezone.localdate().isoformat()

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Nanum", 8)
        canvas.setFillColor(SLATE_500)
        canvas.drawString(margin, margin - 2 * mm, f"{SERVICE_NAME} · {generated} 기준 일정")
        canvas.drawRightString(A4[0] - margin, margin - 2 * mm, f"{canvas.getPageNumber()}쪽")
        canvas.restoreState()

    start, end = snapshot["start_date"], snapshot["end_date"]
    period = f"{_date_label(start, with_year=True)} ~ {_date_label(end)} · {snapshot['nights']}박 {snapshot['nights'] + 1}일"
    story = [
        _logo(),
        Spacer(1, 6 * mm),
        Paragraph(_text(snapshot["title"], bold=True), _style("title", 20, bold=True, space_after=2)),
        Paragraph(_text(period), _style("period", 10.5, SLATE_500)),
        Spacer(1, 7 * mm),
    ]
    if snapshot["hotels"]:
        story += [
            Paragraph(_text("숙소", bold=True), _style("section", 12, bold=True)),
            Spacer(1, 2 * mm),
            _hotel_table(snapshot["hotels"], width),
            Spacer(1, 7 * mm),
        ]
    for index, day in enumerate(snapshot["days"], start=1):
        story += _day_block(index, day, width)
        story.append(Spacer(1, 6 * mm))
    if any(item["expected_arrival"] and not item["time"] for day in snapshot["days"] for item in day["items"]):
        story.append(Paragraph(_text("'예상' 시각은 이동 시간으로 계산한 추정치예요."), _style("note", 8.5, SLATE_500)))

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
