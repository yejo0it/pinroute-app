import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { analyzeReservation, errorDataOf, toErrorMessage } from "../api/client";
import type { ReservationKind, ReservationResult } from "../types/api";

const MAX_BYTES = 10 * 1024 * 1024;
/** 항공권 이미지 여러 장: 개수·합계 크기 상한(서버와 같다) */
const MAX_FILES = 4;
const MAX_TOTAL_BYTES = 10 * 1024 * 1024;
const ACCEPT = "application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png";
const ALLOWED = ["application/pdf", "image/jpeg", "image/png"];
const EXTENSION = /\.(pdf|jpe?g|png)$/i;

const KIND_TEXT: Record<ReservationKind, { title: string; icon: string; hint: string }> = {
  flight: { title: "항공권 예약 확인서", icon: "fas fa-plane", hint: "왕복·경유·다구간 항공권도 구간별로 읽어 와요." },
  hotel: { title: "숙소 예약 확인서", icon: "fas fa-bed", hint: "숙소 이름·주소와 체크인·체크아웃 날짜를 읽어 와요." },
};

/** 업로드 전에 걸러 바로 알려 준다(파일 선택·끌어다 놓기 공통. 서버도 파일 내용으로 다시 확인한다). */
const fileProblem = (file: File) =>
  !ALLOWED.includes(file.type) || !EXTENSION.test(file.name)
    ? "PDF, JPG, PNG 파일만 올릴 수 있어요."
    : file.size > MAX_BYTES
      ? "파일은 10MB 이하로 올려 주세요."
      : file.size === 0
        ? "빈 파일이에요. 다른 파일을 골라 주세요."
        : "";

const isPdf = (file: File) => file.type === "application/pdf";
const sameFile = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
const sizeText = (bytes: number) => (bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)}MB` : `${Math.ceil(bytes / 1024)}KB`);

/** 서버 오류에서 안내 문구와 문제가 된 파일 순서(여러 장 올리기)를 꺼낸다. */
function serverProblem(error: unknown): { message: string; fileIndex: number | null } {
  const data = errorDataOf(error) as Record<string, unknown> | undefined;
  if (data && typeof data === "object" && typeof data.detail === "string") {
    return { message: data.detail, fileIndex: typeof data.file_index === "number" ? data.file_index : null };
  }
  return { message: toErrorMessage(error), fileIndex: null };
}

type Phase =
  | { status: "idle" }
  | { status: "analyzing"; files: File[] }
  | { status: "failed"; files: File[]; message: string; fileIndex: number | null };

interface ReservationUploadProps {
  kind: ReservationKind;
  /** 분석이 끝나면 호출된다(검증된 예약 정보와 오류·경고) */
  onAnalyzed: (result: ReservationResult) => void;
  /** 분석을 건너뛰고 직접 입력하기로 했을 때 */
  onManual: () => void;
  disabled?: boolean;
}

/**
 * 예약 확인서 업로드 칸(항공권 / 숙소). 파일 선택 또는 끌어다 놓기 → 분석 중(취소 가능) → 실패 시 재시도·직접 입력.
 * PDF와 숙소 파일은 한 개를 고르면 바로 분석한다. 항공권 이미지(JPG·PNG)는 출국편·귀국편처럼 여러 장(최대 4장)을
 * 모아 목록에서 확인·삭제한 뒤 한 번에 분석한다(서버가 하나의 예약 정보로 합친다).
 * 여행 생성 화면과 분리된 독립 컴포넌트라 새 여행 만들기('예약 정보로 만들기')와 기존 여행에 추가 화면이 그대로 쓸 수 있다.
 */
export default function ReservationUpload({ kind, onAnalyzed, onManual, disabled = false }: ReservationUploadProps) {
  const [phase, setPhase] = useState<Phase>({ status: "idle" });
  const [staged, setStaged] = useState<File[]>([]);
  const [notice, setNotice] = useState("");
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const copy = KIND_TEXT[kind];
  const multiple = kind === "flight";

  // 화면을 떠나면 진행 중인 분석 요청을 취소한다.
  useEffect(() => () => abortRef.current?.abort(), []);

  const analyze = async (files: File[]) => {
    const controller = new AbortController();
    abortRef.current = controller;
    setNotice("");
    setPhase({ status: "analyzing", files });
    try {
      const result = await analyzeReservation(kind, files.length === 1 ? files[0] : files, controller.signal);
      if (controller.signal.aborted) return;
      setPhase({ status: "idle" });
      setStaged([]);
      onAnalyzed(result);
    } catch (error) {
      if (controller.signal.aborted) return; // 사용자가 취소한 경우
      setPhase({ status: "failed", files, ...serverProblem(error) });
    }
  };

  /** 고르거나 끌어다 놓은 파일을 같은 규칙으로 확인한다. */
  const addFiles = (incoming: File[]) => {
    if (incoming.length === 0) return;
    setNotice("");
    const invalid = incoming.find((file) => fileProblem(file));
    if (invalid) {
      setPhase({ status: "failed", files: [invalid], message: fileProblem(invalid), fileIndex: null });
      return;
    }
    // PDF와 숙소 파일은 한 개만, 고르면 바로 분석한다(기존 방식).
    if (!multiple || incoming.some(isPdf)) {
      if (incoming.length > 1 || staged.length > 0) {
        const message = multiple
          ? "PDF는 한 번에 한 개만 올릴 수 있어요. 여러 장은 JPG·PNG 이미지로 올려 주세요."
          : "숙소 예약 확인서는 한 번에 한 개만 올릴 수 있어요.";
        setPhase({ status: "failed", files: [], message, fileIndex: null });
        return;
      }
      analyze(incoming);
      return;
    }
    // 항공권 이미지는 목록에 모은다(같은 파일은 한 번만, 개수·합계 크기 상한).
    const next = [...staged];
    const skipped: string[] = [];
    for (const file of incoming) {
      if (next.some((item) => sameFile(item, file))) skipped.push(`${file.name}: 이미 추가한 파일이에요.`);
      else if (next.length >= MAX_FILES) skipped.push(`${file.name}: 이미지는 ${MAX_FILES}장까지 올릴 수 있어요.`);
      else if (next.reduce((sum, item) => sum + item.size, file.size) > MAX_TOTAL_BYTES)
        skipped.push(`${file.name}: 이미지는 합계 10MB 이하로 올려 주세요.`);
      else next.push(file);
    }
    setStaged(next);
    setNotice(skipped.join("\n"));
    setPhase({ status: "idle" });
  };

  const pick = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = ""; // 같은 파일을 다시 골라도 반응하도록
    addFiles(files);
  };

  const removeStaged = (index: number) => {
    setStaged(staged.filter((_, i) => i !== index));
    setNotice("");
    if (phase.status === "failed") setPhase({ status: "idle" });
  };

  const cancel = () => {
    abortRef.current?.abort();
    setPhase({ status: "idle" });
  };

  const busy = phase.status === "analyzing";
  const canDrop = !disabled && !busy;

  // 끌어다 놓기: 칸 안의 자식 요소를 지날 때 깜빡이지 않도록 들어오고 나간 횟수를 센다.
  const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer.types).includes("Files");
  const onDragEnter = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepth.current += 1;
    if (canDrop) setDragging(true);
  };
  const onDragOver = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = canDrop ? "copy" : "none";
  };
  const onDragLeave = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  };
  const onDrop = (event: DragEvent) => {
    if (!hasFiles(event)) return;
    event.preventDefault(); // 브라우저가 파일을 새 탭으로 열지 않게
    dragDepth.current = 0;
    setDragging(false);
    if (canDrop) addFiles(Array.from(event.dataTransfer.files));
  };

  const failedFiles = phase.status === "failed" ? phase.files : [];
  const badIndex = phase.status === "failed" ? phase.fileIndex : null;
  const canRetry =
    phase.status === "failed" && phase.files.length > 0 && phase.files.every((file) => !fileProblem(file)) && phase.fileIndex === null;

  return (
    <section
      aria-label={copy.title}
      onDragEnter={onDragEnter}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      className={`relative rounded-2xl border bg-white p-5 shadow-sm transition-colors ${
        dragging ? "border-indigo-400 ring-2 ring-indigo-100" : "border-slate-200"
      }`}
    >
      {dragging && (
        <div
          className="pointer-events-none absolute inset-1.5 z-10 flex items-center justify-center rounded-xl border-2 border-dashed border-indigo-300 bg-indigo-50/90 text-sm font-semibold text-indigo-600"
          aria-hidden="true"
        >
          <i className="fas fa-file-upload mr-2" />
          여기에 놓으면 파일이 추가돼요
        </div>
      )}
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600" aria-hidden="true">
          <i className={copy.icon} />
        </span>
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-slate-900">{copy.title}</h3>
          <p className="text-xs text-slate-500">{copy.hint}</p>
        </div>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept={ACCEPT}
        multiple={multiple}
        onChange={pick}
        className="hidden"
        aria-label={`${copy.title} 파일 선택`}
      />

      {phase.status === "analyzing" ? (
        <div className="mt-4 flex items-center gap-3 rounded-xl bg-slate-50 px-3 py-3" role="status" aria-live="polite">
          <i className="fas fa-spinner fa-spin text-indigo-500" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-slate-800">
              {phase.files.length > 1 ? `이미지 ${phase.files.length}장` : phase.files[0]?.name}
            </p>
            <p className="text-xs text-slate-500">예약 정보를 읽고 있어요. 최대 1분쯤 걸려요.</p>
          </div>
          <button type="button" onClick={cancel} className="shrink-0 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-white">
            취소
          </button>
        </div>
      ) : (
        <>
          {phase.status === "failed" && (
            <div role="alert" className="mt-4 rounded-xl bg-rose-50 px-3 py-3">
              {failedFiles.length === 1 && staged.length === 0 && (
                <p className="truncate text-xs font-medium text-slate-600">{failedFiles[0].name}</p>
              )}
              <p className="mt-0.5 text-sm text-rose-700">{phase.message}</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {canRetry && (
                  <button
                    type="button"
                    onClick={() => analyze(phase.files)}
                    disabled={disabled}
                    className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 shadow-sm hover:bg-rose-100"
                  >
                    다시 시도
                  </button>
                )}
                {staged.length === 0 && (
                  <button
                    type="button"
                    onClick={() => inputRef.current?.click()}
                    disabled={disabled}
                    className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
                  >
                    다른 파일 선택
                  </button>
                )}
              </div>
            </div>
          )}

          {staged.length > 0 && (
            <ul className="mt-4 space-y-1.5" aria-label="올릴 항공권 이미지">
              {staged.map((file, index) => (
                <li
                  key={`${file.name}-${file.size}-${file.lastModified}`}
                  className={`flex items-center gap-2 rounded-xl px-3 py-2 text-sm ${
                    badIndex === index ? "bg-rose-50 text-rose-700" : "bg-slate-50 text-slate-700"
                  }`}
                >
                  <i className="fas fa-image text-xs text-slate-400" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate">{file.name}</span>
                  <span className="shrink-0 text-xs text-slate-400">{sizeText(file.size)}</span>
                  <button
                    type="button"
                    onClick={() => removeStaged(index)}
                    disabled={disabled}
                    className="shrink-0 rounded-lg px-1.5 py-0.5 text-xs text-slate-400 hover:bg-rose-50 hover:text-rose-500"
                    aria-label={`${file.name} 삭제`}
                  >
                    <i className="fas fa-times" aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {notice && (
            <p className="mt-2 whitespace-pre-line text-xs text-amber-600" role="status">
              {notice}
            </p>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            {staged.length > 0 ? (
              <>
                <button
                  type="button"
                  onClick={() => analyze(staged)}
                  disabled={disabled || busy}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:bg-slate-200 disabled:text-slate-400"
                >
                  <i className="fas fa-magic text-xs" aria-hidden="true" />
                  예약 정보 읽기 ({staged.length}장)
                </button>
                {staged.length < MAX_FILES && (
                  <button
                    type="button"
                    onClick={() => inputRef.current?.click()}
                    disabled={disabled || busy}
                    className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-50"
                  >
                    이미지 추가
                  </button>
                )}
              </>
            ) : (
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                disabled={disabled || busy}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:bg-slate-200 disabled:text-slate-400"
              >
                <i className="fas fa-file-upload text-xs" aria-hidden="true" />
                파일 선택
              </button>
            )}
            <button
              type="button"
              onClick={onManual}
              disabled={disabled}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-50"
            >
              직접 입력
            </button>
            <span className="text-xs text-slate-400">PDF(5쪽 이하) · JPG · PNG, 10MB 이하</span>
          </div>
          <p className="mt-2 text-xs text-slate-400">
            {multiple
              ? `파일을 이 칸에 끌어다 놓아도 돼요. 출국편·귀국편 이미지는 최대 ${MAX_FILES}장까지 함께 올릴 수 있어요.`
              : "파일을 이 칸에 끌어다 놓아도 돼요."}
          </p>
        </>
      )}
    </section>
  );
}
