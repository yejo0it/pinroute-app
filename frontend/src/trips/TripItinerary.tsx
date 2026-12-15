import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { ItineraryItem, ItineraryKind, ItineraryLeg } from "../types/api";
import RouteLeg, { RouteLegSkeleton } from "./RouteLeg";
import { PlaceCredit, PlaceThumb, hasCreditRow, hasPlacePhoto, usePlacePhoto } from "./PlacePhoto";
import { PIN_STYLE } from "./TripMap";
import { pinKind, stopKey } from "./tripDays";

export const KIND_STYLE: Record<ItineraryKind, { icon: string; tile: string; label: string }> = {
  flight: { icon: "fas fa-plane", tile: "bg-violet-100 text-violet-600", label: "항공편" },
  hotel: { icon: "fas fa-bed", tile: "bg-rose-100 text-rose-500", label: "숙소" },
  airport: { icon: "fas fa-plane-departure", tile: "bg-indigo-100 text-indigo-600", label: "공항" },
  sight: { icon: "fas fa-landmark", tile: "bg-emerald-100 text-emerald-600", label: "관광지" },
  restaurant: { icon: "fas fa-utensils", tile: "bg-orange-100 text-orange-500", label: "식당" },
  cafe: { icon: "fas fa-coffee", tile: "bg-amber-100 text-amber-600", label: "카페" },
};

interface ItineraryCardProps {
  item: ItineraryItem;
  first: boolean;
  last: boolean;
  /** 위치별 일정 순서 번호 (stopKey -> 번호). 지도 핀과 같은 번호다. */
  numbers: Map<string, number>;
  onRemove: (id: number) => void;
  onEdit: (item: ItineraryItem) => void;
  /** 직전 일정 -> 이 일정 이동 구간 (두 번째 카드부터). 없으면 그리지 않는다. */
  leg?: ReactNode;
}

/** 등록 숙소(새 여행 만들기·예약 정보·숙소 추가)에서 만든 숙소 카드: 숙소 수정 화면으로 고친다. */
export const isRegisteredHotelCard = (item: ItineraryItem) => item.source === "auto" && item.kind === "hotel";

/** 수정할 수 있는 카드 (등록 정보에서 만든 항공 카드는 등록 정보·AI로 관리한다) */
export const canEditItem = (item: ItineraryItem) => item.source !== "auto" || isRegisteredHotelCard(item);

/** 장소를 다시 검색해 바꿀 수 있는 카드 (직접·AI로 추가한 장소. 항공편은 시간만 바꾼다) */
export const canResearchPlace = (item: ItineraryItem) => item.source !== "auto" && item.kind !== "flight";

/** 일정 카드: 타임라인 점, 드래그 손잡이, 이름 + 순서 번호, 주소, 전화·영업시간, 수정(연필)·삭제(x) */
function ItineraryCard({ item, first, last, numbers, onRemove, onEdit, leg }: ItineraryCardProps) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } =
    useSortable({ id: item.id });
  const style = KIND_STYLE[item.kind];
  // 장소 사진: 카드가 화면에 보일 때 한 번 받는다. 없거나 실패하면 아래 종류 아이콘 그대로.
  const photo = usePlacePhoto(item.place_id, hasPlacePhoto(item));
  const photoRef = photo.ref;
  // 드래그 정렬 요소와 사진 지연 로딩 관찰 요소가 같은 <li>를 가리키도록 ref를 합친다.
  const setRefs = useCallback(
    (node: HTMLLIElement | null) => {
      setNodeRef(node);
      photoRef.current = node;
    },
    [setNodeRef, photoRef],
  );
  // 일정 순서 번호 (항공편은 출발지 쪽 공항을 빼므로 현지 공항 번호만 남는다)
  const pins = item.stops.flatMap((stop, index) => {
    const number = numbers.get(stopKey(item.id, index));
    return number ? [{ number, badge: PIN_STYLE[pinKind(item, stop)].badge }] : [];
  });

  return (
    <li
      ref={setRefs}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`relative grid grid-cols-[0.75rem_minmax(0,1fr)] gap-x-3 ${isDragging ? "z-10" : ""}`}
    >
      {/* 이동 구간: 카드 위 한 줄(위쪽 행). 타임라인 점선이 구간 옆으로 이어지고, 점은 카드 높이에 맞춘다. */}
      {leg && (
        <>
          <div className="flex justify-center" aria-hidden="true">
            <span className="w-0 self-stretch border-l-2 border-dashed border-slate-200" />
          </div>
          <div className="min-w-0">{leg}</div>
        </>
      )}

      {/* 타임라인: 첫 일정은 채운 점, 나머지는 빈 점. 점 사이를 점선으로 잇는다. */}
      <div className="flex flex-col items-center pt-6" aria-hidden="true">
        <span
          className={`h-3 w-3 rounded-full border-2 ${first ? "border-indigo-500 bg-indigo-500" : "border-slate-300 bg-white"}`}
        />
        {!last && <span className="w-0 flex-1 border-l-2 border-dashed border-slate-200" />}
      </div>

      <div className={`min-w-0 ${last ? "" : "pb-3"}`}>
        <div
          className={`relative rounded-2xl border bg-white p-4 transition-shadow ${
            // 사진 출처를 오른쪽 아래에 두는 카드는 그 자리를 비워 둔다.
            hasCreditRow(photo.state) ? "pb-7" : ""
          } ${isDragging ? "border-indigo-200 shadow-lg" : "border-slate-100 shadow-sm"}`}
        >
          <div className="flex gap-4">
            <button
              ref={setActivatorNodeRef}
              type="button"
              {...attributes}
              {...listeners}
              aria-label={`${item.title} 순서 옮기기 (끌어서 이동, 키보드는 스페이스 후 화살표)`}
              title="끌어서 순서 바꾸기"
              className="-ml-1 flex w-5 shrink-0 cursor-grab touch-none items-center justify-center rounded-md text-slate-300 hover:bg-slate-50 hover:text-slate-500 active:cursor-grabbing"
            >
              <i className="fas fa-grip-vertical text-xs" aria-hidden="true" />
            </button>

            <PlaceThumb
              state={photo.state}
              title={item.title}
              fallback={
                <span
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${style.tile}`}
                  aria-hidden="true"
                >
                  <i className={style.icon} />
                </span>
              }
            />

            <div className="min-w-0 flex-1">
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-center gap-1.5">
                  <p className="truncate text-base font-semibold text-slate-900">{item.title}</p>
                  {pins.map((pin) => (
                    <span
                      key={pin.number}
                      className={`flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full px-1 text-[10px] font-bold text-white ${pin.badge}`}
                      aria-label={`일정 순서 ${pin.number}번`}
                      title={`일정 순서 ${pin.number}번`}
                    >
                      {pin.number}
                    </span>
                  ))}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <span className="text-xs tabular-nums text-slate-400">{item.time ?? item.time_label}</span>
                  {canEditItem(item) && (
                    <button
                      type="button"
                      onClick={() => onEdit(item)}
                      aria-label={`${item.title} 수정`}
                      title="수정"
                      className="flex h-6 w-6 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-indigo-50 hover:text-indigo-600"
                    >
                      <i className="fas fa-pen text-[11px]" aria-hidden="true" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => onRemove(item.id)}
                    aria-label={`${item.title} 삭제`}
                    title="삭제"
                    className="flex h-6 w-6 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-rose-50 hover:text-rose-500"
                  >
                    <i className="fas fa-times text-xs" aria-hidden="true" />
                  </button>
                </div>
              </div>
              {item.subtitle && <p className="text-xs text-slate-500">{item.subtitle}</p>}

              {/* 넓은 카드에서는 항목 이름 옆에 값을 이어 읽도록 왼쪽에 모은다. */}
              <dl className="mt-2 space-y-1.5 text-xs">
                {item.stops.map((stop, index) => (
                  <div key={index} className="flex items-baseline gap-3">
                    <dt className="w-12 shrink-0 text-slate-400">{stop.caption}</dt>
                    <dd className="min-w-0 flex-1 truncate font-medium text-slate-700">{stop.label}</dd>
                  </div>
                ))}
              </dl>

              {(item.phone || item.opening_hours.length > 0) && (
                <div className="mt-2.5 space-y-1.5 text-xs text-slate-500 sm:flex sm:flex-wrap sm:items-start sm:gap-x-8 sm:space-y-0 sm:gap-y-1.5">
                  {item.phone && (
                    <p>
                      <i className="fas fa-phone mr-1.5 text-slate-300" aria-hidden="true" />
                      <a href={`tel:${item.phone}`} className="hover:text-indigo-600">
                        {item.phone}
                      </a>
                    </p>
                  )}
                  {item.opening_hours.length > 0 && (
                    <details>
                      <summary className="cursor-pointer select-none">
                        <i className="far fa-clock mr-1.5 text-slate-300" aria-hidden="true" />
                        영업일·영업시간
                      </summary>
                      <ul className="mt-1 space-y-0.5 pl-5">
                        {item.opening_hours.map((line) => (
                          <li key={line}>{line}</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              )}
            </div>
          </div>
          <PlaceCredit state={photo.state} />
        </div>
      </div>
    </li>
  );
}

interface TripItineraryProps {
  items: ItineraryItem[];
  numbers: Map<string, number>;
  onReorder: (items: ItineraryItem[]) => void;
  onRemove: (id: number) => void;
  onEdit: (item: ItineraryItem) => void;
  /** 이동 구간: `${직전 카드 id}-${이 카드 id}` -> 구간. 없으면 구간을 그리지 않는다. */
  legs?: Map<string, ItineraryLeg>;
  legsLoading?: boolean;
  /** 일본 대중교통 구간을 펼칠 때 그 구간의 상세 경로를 새로 조회한다 */
  onLoadTransit?: (leg: ItineraryLeg) => Promise<ItineraryLeg>;
}

/** 펼친 일본 대중교통 구간의 상세 경로(펼친 동안만 보유). leg가 없으면 불러오는 중. sig: 펼칠 때 두 카드의 출발·도착 조건 */
type OpenTransit = { key: string; sig: string; leg?: ItineraryLeg };

/** 구간의 출발지·도착지·출발 시각을 정하는 두 카드의 값. 바뀌면(구간 목록을 다시 받기 전이라도) 펼친 상세 경로를 버린다. */
const legSignature = (from?: ItineraryItem, to?: ItineraryItem) =>
  JSON.stringify([
    from?.day,
    from?.time,
    from?.expected_arrival,
    from?.stay_minutes,
    from?.stops.map((stop) => [stop.lat, stop.lng]),
    to?.stops.map((stop) => [stop.lat, stop.lng]),
  ]);

/** 그날의 일정 카드 목록. 손잡이를 끌어(또는 키보드로) 순서를 바꾸고, x로 뺀다. 모두 저장된다. */
export default function TripItinerary({
  items,
  numbers,
  onReorder,
  onRemove,
  onEdit,
  legs,
  legsLoading,
  onLoadTransit,
}: TripItineraryProps) {
  // 펼친 이동 구간(기본은 모두 접힘)
  const [openLegs, setOpenLegs] = useState<Set<string>>(new Set());
  const toggleLeg = (key: string) =>
    setOpenLegs((current) => {
      const next = new Set(current);
      if (!next.delete(key)) next.add(key);
      return next;
    });

  // 일본 대중교통 상세 경로: NAVITIME 응답은 캐시·저장하지 않는다(이용규약). 펼친 동안만 들고, 접거나 화면을 떠나거나
  // 출발지·도착지·출발 시각(transit_key)이 바뀌면 버린다. 다시 펼치면 새로 조회한다.
  // 같은 구간의 요청이 아직 진행 중이면 새로 보내지 않고 그 응답을 기다린다(반복 클릭·접었다 바로 펼침).
  const [openTransit, setOpenTransit] = useState<Map<string, OpenTransit>>(new Map());
  const inFlight = useRef<Map<string, { key: string; request: Promise<ItineraryLeg> }>>(new Map());
  const signatureOf = (pair: string) => {
    const [from, to] = pair.split("-").map(Number);
    return legSignature(
      items.find((item) => item.id === from),
      items.find((item) => item.id === to),
    );
  };
  const toggleTransit = (pair: string, leg: ItineraryLeg) => {
    const key = leg.transit_key ?? "";
    const sig = signatureOf(pair);
    if (openTransit.has(pair)) {
      setOpenTransit((current) => {
        const next = new Map(current);
        next.delete(pair);
        return next;
      });
      return;
    }
    setOpenTransit((current) => new Map(current).set(pair, { key, sig }));
    let pending = inFlight.current.get(pair);
    if (!pending || pending.key !== key) {
      const request = (onLoadTransit ? onLoadTransit(leg) : Promise.reject(new Error("no loader")))
        // 일정이 그사이 바뀌었거나 네트워크 오류: Google 지도 링크로 안내한다(다시 펼치면 다시 조회한다).
        .catch((): ItineraryLeg => ({ ...leg, lazy: false, status: "not_found", steps: [], transit_error: "error" }))
        .finally(() => {
          if (inFlight.current.get(pair)?.request === request) inFlight.current.delete(pair);
        });
      pending = { key, request };
      inFlight.current.set(pair, pending);
    }
    pending.request.then((loaded) =>
      setOpenTransit((current) => {
        const entry = current.get(pair);
        // 그사이 접었거나 구간이 바뀌었으면(늦게 온 이전 요청의 응답) 버린다.
        if (!entry || entry.key !== key || entry.sig !== sig || entry.leg) return current;
        return new Map(current).set(pair, { key, sig, leg: { ...loaded, transit_key: key } });
      }),
    );
  };
  // 일정(출발 시각·장소)이나 구간 목록이 바뀌면 사라졌거나 조건·키가 바뀐 구간의 상세 경로를 버린다.
  useEffect(() => {
    setOpenTransit((current) => {
      let changed = false;
      const next = new Map(current);
      next.forEach((entry, pair) => {
        if (legs?.get(pair)?.transit_key !== entry.key || signatureOf(pair) !== entry.sig) {
          next.delete(pair);
          changed = true;
        }
      });
      return changed ? next : current;
    });
  }, [legs, items]); // eslint-disable-line react-hooks/exhaustive-deps

  const sensors = useSensors(
    // 살짝 움직인 뒤부터 드래그로 본다(버튼 클릭과 구분).
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = items.findIndex((item) => item.id === active.id);
    const to = items.findIndex((item) => item.id === over.id);
    onReorder(arrayMove(items, from, to));
  };

  if (items.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-300 px-4 py-8 text-center">
        <p className="text-sm font-medium text-slate-600">이 날은 아직 일정이 없어요</p>
        <p className="mt-1 text-xs text-slate-400">위 메뉴에서 AI와 함께 만들거나 장소를 직접 추가해 보세요.</p>
      </div>
    );
  }

  return (
    <div>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={items.map((item) => item.id)} strategy={verticalListSortingStrategy}>
          <ol aria-label="일정">
            {items.map((item, index) => {
              // 첫 카드와 항공편 카드 앞에는 구간이 없다(항공편 다음 카드는 도착 공항에서 출발하는 구간)
              const previous = items[index - 1];
              const legKey = previous ? `${previous.id}-${item.id}` : "";
              const leg = previous && item.kind !== "flight" ? legs?.get(legKey) : undefined;
              const legNode = leg ? (
                leg.lazy ? (
                  <RouteLeg
                    leg={leg}
                    legKey={legKey}
                    open={openTransit.has(legKey)}
                    onToggle={() => toggleTransit(legKey, leg)}
                    loaded={openTransit.get(legKey)?.leg}
                  />
                ) : (
                  <RouteLeg leg={leg} legKey={legKey} open={openLegs.has(legKey)} onToggle={toggleLeg} />
                )
              ) : legsLoading && previous && item.kind !== "flight" ? (
                <RouteLegSkeleton />
              ) : null;
              return (
                <ItineraryCard
                  key={item.id}
                  item={item}
                  first={index === 0}
                  last={index === items.length - 1}
                  numbers={numbers}
                  onRemove={onRemove}
                  onEdit={onEdit}
                  leg={legNode}
                />
              );
            })}
          </ol>
        </SortableContext>
      </DndContext>
      <p className="mt-3 text-center text-[11px] text-slate-400">카드를 끌어 순서를 바꿀 수 있어요.</p>
    </div>
  );
}
