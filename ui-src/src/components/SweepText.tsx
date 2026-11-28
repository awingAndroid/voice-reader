import React, { useEffect, useMemo, useRef } from "react";
import { Play } from "lucide-react";
import {
  buildWeightedTimeline,
  findLineBounds,
  splitReadableParagraphs,
} from "../utils/textSync";

interface SweepTextProps {
  displayText: string;
  activeSpan: [number, number] | null;
  highlightSig: string;
  isLiveSweep: boolean;
  audioRef: React.RefObject<HTMLAudioElement | null>;
  chunkDuration: number;
  isPlaying: boolean;
  onReadFromHere?: (remainingText: string) => void;
  onRegisterScrollBack?: (fn: (() => void) | null) => void;
}

export const SweepText: React.FC<SweepTextProps> = ({
  displayText,
  activeSpan,
  highlightSig,
  isLiveSweep,
  audioRef,
  chunkDuration,
  isPlaying,
  onReadFromHere,
  onRegisterScrollBack,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chunkDurRef = useRef(chunkDuration);
  const isPlayingRef = useRef(isPlaying);
  const lastScrolledSigRef = useRef("");

  chunkDurRef.current = chunkDuration;
  isPlayingRef.current = isPlaying;

  const paragraphs = useMemo(() => splitReadableParagraphs(displayText), [displayText]);
  const spanStart = activeSpan?.[0] ?? -1;
  const spanEnd = activeSpan?.[1] ?? -1;

  useEffect(() => {
    const el = containerRef.current;
    if (!el || spanStart < 0 || spanEnd <= spanStart) {
      onRegisterScrollBack?.(null);
      return;
    }

    const slice = displayText.slice(spanStart, spanEnd);
    el.innerHTML = "";
    if (spanStart > 0) {
      el.appendChild(document.createTextNode(displayText.slice(0, spanStart)));
    }

    if (!isLiveSweep) {
      const box = document.createElement("span");
      box.className = "vr-line-active";
      box.textContent = slice;
      el.appendChild(box);
      if (spanEnd < displayText.length) {
        el.appendChild(document.createTextNode(displayText.slice(spanEnd)));
      }
      const scrollFn = () => box.scrollIntoView({ behavior: "smooth", block: "center" });
      onRegisterScrollBack?.(scrollFn);
      if (highlightSig && highlightSig !== lastScrolledSigRef.current) {
        lastScrolledSigRef.current = highlightSig;
        requestAnimationFrame(() => box.scrollIntoView({ behavior: "smooth", block: "nearest" }));
      }
      return () => onRegisterScrollBack?.(null);
    }

    const readDoneEl = document.createElement("span");
    readDoneEl.className = "vr-read-done";
    const lineSweptEl = document.createElement("span");
    lineSweptEl.className = "vr-line-swept";
    const cursorEl = document.createElement("span");
    cursorEl.className = "vr-cursor";
    const lineActiveEl = document.createElement("span");
    lineActiveEl.className = "vr-line-active";
    const suffixNode = document.createTextNode("");
    el.append(readDoneEl, lineSweptEl, cursorEl, lineActiveEl, suffixNode);

    const { weights, total } = buildWeightedTimeline(slice);
    let lastCursorIdx = -1;
    let lastLineStart = -1;

    const applyIdx = (cursorIdx: number, allowAutoScroll: boolean) => {
      const idx = Math.max(0, Math.min(cursorIdx, slice.length));
      if (idx === lastCursorIdx) return;
      lastCursorIdx = idx;
      const [lineStart, lineEnd] = findLineBounds(slice, idx);
      readDoneEl.textContent = slice.slice(0, lineStart);
      lineSweptEl.textContent = slice.slice(lineStart, idx);
      lineActiveEl.textContent = slice.slice(idx, lineEnd);
      suffixNode.textContent = slice.slice(lineEnd) + displayText.slice(spanEnd);
      if (lineStart !== lastLineStart) {
        lastLineStart = lineStart;
        if (allowAutoScroll) {
          cursorEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      }
    };

    const computeCursorIdx = (): number => {
      const aud = audioRef.current;
      const dur = Math.max(0.2, chunkDurRef.current || 1);
      const cur = aud && Number.isFinite(aud.currentTime) && aud.currentTime >= 0 ? aud.currentTime : 0;
      const ratio = Math.max(0, Math.min(1, cur / dur));
      const target = ratio * total;
      let lo = 0;
      let hi = slice.length;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (weights[mid] <= target) lo = mid;
        else hi = mid - 1;
      }
      return lo;
    };

    applyIdx(computeCursorIdx(), false);
    if (highlightSig && highlightSig !== lastScrolledSigRef.current) {
      lastScrolledSigRef.current = highlightSig;
      requestAnimationFrame(() => cursorEl.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    }

    onRegisterScrollBack?.(() => cursorEl.scrollIntoView({ behavior: "smooth", block: "center" }));

    let rafId = 0;
    const tick = () => {
      if (isPlayingRef.current) {
        applyIdx(computeCursorIdx(), true);
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };
    if (isPlayingRef.current) {
      rafId = requestAnimationFrame(tick);
    }

    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      onRegisterScrollBack?.(null);
    };
  }, [displayText, spanStart, spanEnd, highlightSig, isLiveSweep, isPlaying]);

  if (spanStart >= 0 && spanEnd > spanStart) {
    return (
      <div
        ref={containerRef}
        className="whitespace-pre-wrap break-words text-[12.5px] leading-[1.6] text-[var(--vr-fg)]"
      />
    );
  }

  return (
    <div className="flex flex-col gap-1.5 text-[12.5px] leading-[1.6] text-[var(--vr-fg)]">
      {paragraphs.map((p) => (
        <div
          key={p.index}
          onClick={() => onReadFromHere?.(displayText.slice(p.startOffset))}
          title={onReadFromHere ? "点击从此处开始朗读" : undefined}
          className={`group/p relative whitespace-pre-wrap break-words rounded px-1.5 -mx-1.5 py-0.5 transition-colors ${
            onReadFromHere
              ? "cursor-pointer hover:bg-[var(--vr-bg-3)]/80 hover:border-l-2 hover:border-l-[var(--vr-accent)]"
              : ""
          }`}
        >
          {p.text}
          {onReadFromHere && (
            <span className="pointer-events-none ml-1.5 inline-flex items-center gap-0.5 rounded bg-[var(--vr-info-bg)] px-1 py-0.2 text-[10px] font-medium text-[var(--vr-accent)] opacity-0 transition-opacity group-hover/p:opacity-100">
              <Play className="w-2.5 h-2.5 fill-current" /> 从此读
            </span>
          )}
        </div>
      ))}
    </div>
  );
};
