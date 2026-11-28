import React, { useMemo } from "react";
import { ArrowUp, Crosshair, FileText, Folder, Play, Square } from "lucide-react";
import type { DirItem, DocData, ExternalPlayback } from "../types";
import { findSpokenSpan, formatReadableDisplay } from "../utils/textSync";
import { SoundWave } from "./ui";
import { SweepText } from "./SweepText";

interface DocTabProps {
  pathInput: string;
  onPathInputChange: (val: string) => void;
  onOpenPath: () => void;
  quickRoots: { label: string; path: string }[];
  currentDir: string;
  parentDir: string;
  dirItems: DirItem[];
  onBrowseDir: (dirPath?: string) => void;
  currentDoc: DocData | null;
  onOpenDoc: (filePath: string) => void;
  onCloseDoc: () => void;
  onReadText: (text: string, label: string, itemKey: string) => void;
  onStopPlayback: () => void;
  activeItemKey: string;
  isPlaying: boolean;
  isLoading: boolean;
  localQueue: string[];
  localChunkIndex: number;
  playbackToken: number;
  chunkDuration: number;
  audioRef: React.RefObject<HTMLAudioElement | null>;
  externalPlayback: ExternalPlayback | null;
  isDocTabActive: boolean;
  onRegisterScrollBack: (fn: (() => void) | null) => void;
  hasScrollBack: boolean;
  onTriggerScrollBack: () => void;
}

export const DocTab: React.FC<DocTabProps> = ({
  pathInput,
  onPathInputChange,
  onOpenPath,
  quickRoots,
  currentDir,
  parentDir,
  dirItems,
  onBrowseDir,
  currentDoc,
  onOpenDoc,
  onCloseDoc,
  onReadText,
  onStopPlayback,
  activeItemKey,
  isPlaying,
  isLoading,
  localQueue,
  localChunkIndex,
  playbackToken,
  chunkDuration,
  audioRef,
  externalPlayback,
  isDocTabActive,
  onRegisterScrollBack,
  hasScrollBack,
  onTriggerScrollBack,
}) => {
  const isLocalLive = (isPlaying || isLoading) && localQueue.length > 0;
  const hl = useMemo(() => {
    if (isLocalLive && localQueue[localChunkIndex]) {
      return {
        chunk: localQueue[localChunkIndex],
        sig: `local:${playbackToken}:${localChunkIndex}`,
        itemKey: activeItemKey,
        isLive: true,
      };
    }
    if (externalPlayback?.active && externalPlayback.chunk_text) {
      return {
        chunk: externalPlayback.chunk_text,
        sig: `ext:${externalPlayback.conversation_id}:${externalPlayback.chunk_index}:${externalPlayback.chunk_text.slice(0, 20)}`,
        itemKey: "",
        isLive: false,
      };
    }
    return null;
  }, [isLocalLive, localQueue, localChunkIndex, playbackToken, activeItemKey, externalPlayback]);

  const { matchedParaIdx, matchedSpan } = useMemo(() => {
    if (!currentDoc || !hl || (!hl.itemKey.startsWith("doc:") && !isDocTabActive)) {
      return { matchedParaIdx: -1, matchedSpan: null as [number, number] | null };
    }
    const startIdx = hl.itemKey.startsWith("doc:") ? Number(hl.itemKey.slice(4)) || 0 : 0;
    for (const p of currentDoc.paragraphs) {
      if (p.index < startIdx) continue;
      const sp = findSpokenSpan(formatReadableDisplay(p.text), hl.chunk);
      if (sp) {
        return { matchedParaIdx: p.index, matchedSpan: sp };
      }
    }
    return { matchedParaIdx: -1, matchedSpan: null };
  }, [currentDoc, hl, isDocTabActive]);

  const readJoinedFrom = (startIndex: number) => {
    if (!currentDoc) return;
    const joined = currentDoc.paragraphs
      .slice(startIndex)
      .map((x) => (x.heading ? `${x.heading}\n${x.text}` : x.text))
      .join("\n\n");
    const label = startIndex === 0 ? currentDoc.name : `${currentDoc.name} · 第${startIndex + 1}段起`;
    onReadText(joined, label, `doc:${startIndex}`);
  };

  return (
    <div className="relative flex flex-col gap-2.5 pb-4">
      <div className="flex items-center gap-1.5">
        <input
          type="text"
          value={pathInput}
          onChange={(e) => onPathInputChange(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && onOpenPath()}
          placeholder="输入目录或文档绝对路径（.md / .txt 等）"
          className="min-w-0 flex-1 rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2.5 py-1.5 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
        />
        <button
          type="button"
          onClick={onOpenPath}
          className="rounded-md bg-[var(--vr-accent)] px-3 py-1.5 text-[12px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer shrink-0"
        >
          打开
        </button>
      </div>

      {quickRoots.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {quickRoots.map((r) => (
            <button
              key={r.path}
              type="button"
              title={r.path}
              onClick={() => onBrowseDir(r.path)}
              className="rounded-full border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2.5 py-0.5 text-[11px] text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] hover:text-[var(--vr-fg)] cursor-pointer"
            >
              {r.label}
            </button>
          ))}
        </div>
      )}

      {!currentDoc ? (
        <div className="overflow-hidden rounded-lg border border-[var(--vr-border)] bg-[var(--vr-bg-2)]">
          <div className="flex items-center justify-between gap-2 border-b border-[var(--vr-border)] bg-[var(--vr-bg-3)] px-2.5 py-1.5">
            <span className="truncate text-[11px] text-[var(--vr-fg-2)]">{currentDir}</span>
            <button
              type="button"
              disabled={!parentDir}
              onClick={() => parentDir && onBrowseDir(parentDir)}
              className="inline-flex items-center gap-1 rounded border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2 py-0.5 text-[11px] text-[var(--vr-fg)] disabled:opacity-45 cursor-pointer shrink-0"
            >
              <ArrowUp className="w-3 h-3" /> 上一级
            </button>
          </div>
          <div className="max-h-[380px] overflow-y-auto divide-y divide-[var(--vr-border)]">
            {dirItems.length === 0 ? (
              <div className="py-8 text-center text-[12px] text-[var(--vr-fg-2)]">
                目录下没有可朗读的文本文件
              </div>
            ) : (
              dirItems.map((item) => (
                <button
                  key={item.path}
                  type="button"
                  onClick={() =>
                    item.kind === "dir" ? onBrowseDir(item.path) : onOpenDoc(item.path)
                  }
                  className="flex w-full items-center justify-between gap-2 px-2.5 py-2 text-left text-[12px] text-[var(--vr-fg)] hover:bg-[var(--vr-bg-3)] cursor-pointer"
                >
                  <span className="flex items-center gap-2 truncate">
                    {item.kind === "dir" ? (
                      <Folder className="w-3.5 h-3.5 text-[var(--vr-accent)] shrink-0" />
                    ) : (
                      <FileText className="w-3.5 h-3.5 text-[var(--vr-fg-2)] shrink-0" />
                    )}
                    <span className="truncate">{item.name}</span>
                  </span>
                  <span className="text-[11px] text-[var(--vr-fg-2)] shrink-0">
                    {item.kind === "dir"
                      ? "目录"
                      : item.size_bytes !== undefined
                        ? `${Math.max(1, Math.round(item.size_bytes / 1024))} KB`
                        : ""}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-3 py-2">
            <div className="min-w-0 flex flex-col">
              <strong className="truncate text-[12.5px]">{currentDoc.name}</strong>
              <span className="text-[11px] text-[var(--vr-fg-2)]">
                {currentDoc.paragraphs.length} 段 · {currentDoc.char_count} 字
              </span>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={onCloseDoc}
                className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[11px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
              >
                换文件
              </button>
              <button
                type="button"
                onClick={() => readJoinedFrom(0)}
                className="inline-flex items-center gap-1 rounded bg-[var(--vr-accent)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
              >
                <Play className="w-3 h-3 fill-current" /> 从头连读
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-2">
            {currentDoc.paragraphs.map((p) => {
              const itemKey = `doc:${p.index}`;
              const isLocalCurrent = activeItemKey === itemKey && (isPlaying || isLoading);
              const isHlActive = p.index === matchedParaIdx;
              const isCurrent = isLocalCurrent || isHlActive;
              const cleanPara = formatReadableDisplay(p.text);

              return (
                <div
                  key={p.index}
                  className={`flex flex-col gap-1.5 rounded-lg border p-2.5 transition-colors ${
                    isCurrent
                      ? "border-[var(--vr-accent)] bg-[var(--vr-bg-2)] shadow-[0_0_0_1px_var(--vr-accent)]"
                      : "border-[var(--vr-border)] bg-[var(--vr-bg-2)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0 text-[11px] text-[var(--vr-fg-2)]">
                      <span className="truncate">
                        {p.heading ? `${p.heading} · ${p.char_count} 字` : `第 ${p.index + 1} 段 · ${p.char_count} 字`}
                      </span>
                      {isCurrent && <SoundWave active={isPlaying || Boolean(externalPlayback?.active)} />}
                    </div>
                    <button
                      type="button"
                      onClick={() => (isLocalCurrent ? onStopPlayback() : readJoinedFrom(p.index))}
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium cursor-pointer shrink-0 ${
                        isLocalCurrent
                          ? "border border-[var(--vr-border)] bg-[var(--vr-bg-3)] text-[var(--vr-fg)]"
                          : "bg-[var(--vr-accent)] text-[var(--vr-accent-fg)] hover:opacity-90"
                      }`}
                    >
                      {isLocalCurrent ? (
                        <>
                          <Square className="w-2.5 h-2.5 fill-current" /> 停止
                        </>
                      ) : (
                        <>
                          <Play className="w-2.5 h-2.5 fill-current" /> 从此段起读
                        </>
                      )}
                    </button>
                  </div>

                  <SweepText
                    displayText={cleanPara}
                    activeSpan={isHlActive ? matchedSpan : null}
                    highlightSig={hl?.sig || ""}
                    isLiveSweep={Boolean(hl?.isLive)}
                    audioRef={audioRef}
                    chunkDuration={chunkDuration}
                    isPlaying={isPlaying}
                    onReadFromHere={() => readJoinedFrom(p.index)}
                    onRegisterScrollBack={isHlActive ? onRegisterScrollBack : undefined}
                  />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {hasScrollBack && currentDoc && (
        <div className="sticky bottom-2 flex justify-end pointer-events-none">
          <button
            type="button"
            onClick={onTriggerScrollBack}
            className="pointer-events-auto inline-flex items-center gap-1 rounded-full border border-[var(--vr-accent)]/50 bg-[var(--vr-bg)]/95 px-2.5 py-1 text-[11px] font-medium text-[var(--vr-accent)] shadow-md backdrop-blur hover:bg-[var(--vr-info-bg)] cursor-pointer"
          >
            <Crosshair className="w-3 h-3" /> 定位当前行
          </button>
        </div>
      )}
    </div>
  );
};
