/**
 * 트립, 트립! 브랜드 아이콘. 타일 안에 "TRIP"을 두 줄로 쓴다(public/favicon.svg와 같은 모양).
 * 두 줄의 폭은 textLength로 고정해 글꼴이 달라도 타일 안에 맞게 들어간다.
 */

interface PinRouteMarkProps {
  size?: number;
  /** 윗줄 색 (색 배경 위 #FFFFFF, 흰 배경 위 #4F46E5) */
  color?: string;
  /** 아랫줄 색 (색 배경 위 인디고-200, 흰 배경 위 인디고-400) */
  accent?: string;
  className?: string;
}

/** 마크만("TRIP / TRIP"). color는 윗줄, accent는 아랫줄 색이다. */
export function PinRouteMark({ size = 64, color = "#FFFFFF", accent = "#C7D2FE", className = "" }: PinRouteMarkProps) {
  const line = { x: 32, textAnchor: "middle", textLength: 46, lengthAdjust: "spacingAndGlyphs", fontSize: 22 } as const;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <g fontFamily="Pretendard, Arial, Helvetica, sans-serif" fontWeight={800}>
        <text {...line} y={29} fill={color}>
          TRIP
        </text>
        <text {...line} y={51} fill={accent}>
          TRIP
        </text>
      </g>
    </svg>
  );
}

/**
 * 타일 안의 마크. 112px 기준 radius 30px(≈26.8%).
 * inverse는 인디고 배경 위에 둘 때 쓰는 흰 타일 + 인디고 마크다.
 */
interface PinRouteAppIconProps {
  size?: number;
  inverse?: boolean;
  className?: string;
}

export function PinRouteAppIcon({ size = 112, inverse = false, className = "" }: PinRouteAppIconProps) {
  return (
    <span
      className={`inline-flex items-center justify-center ${
        inverse ? "bg-white" : "bg-indigo-600"
      } ${className}`}
      style={{ width: size, height: size, borderRadius: size * 0.268 }}
    >
      <PinRouteMark
        size={size}
        color={inverse ? "#4F46E5" : "#FFFFFF"}
        accent={inverse ? "#818CF8" : "#C7D2FE"}
      />
    </span>
  );
}

/** 워드마크 "트립, " + "트립!". tone="light"는 색 배경 위(흰색 + 인디고-200). */
interface PinRouteWordmarkProps {
  tone?: "dark" | "light";
  className?: string;
}

export function PinRouteWordmark({ tone = "dark", className = "" }: PinRouteWordmarkProps) {
  const [first, second] =
    tone === "light" ? ["text-white", "text-indigo-200"] : ["text-slate-900", "text-indigo-600"];
  return (
    <span className={`whitespace-nowrap font-brand font-extrabold tracking-[-0.03em] ${className}`}>
      <span className={first}>트립, </span>
      <span className={second}>트립!</span>
    </span>
  );
}
