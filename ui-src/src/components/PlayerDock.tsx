import React from "react";
import { Pause, Play, SkipBack, SkipForward, Square, Volume2, VolumeX } from "lucide-react";
import type { ExternalPlayback } from "../types";
import { formatTime } from "../utils/textSync";
import { RadixSlider, SoundWave, Tip } from "./ui";

interface PlayerDockProps {
  hasQueue: boolean;
  isPlaying: boolean;
  isLoading: boolean;
  isPausedAudio: boolean;
  globalPaused: boolean;
  chunkIndex: number;
  chunkCount: number;
  sourceLabel: string;
  currentChunkText: string;
  totalElapsed: number;
  totalDuration: number;
  allExact: boolean;
  volume: number;
  muted: boolean;
  speed: number;
  externalPlayback: ExternalPlayback | null;
  onSeekPreview: (sec: number) => void;
  onSeekCommit: (sec: number) => void;
  onPrevChunk: () => void;
  onTogglePlayPause: () => void;
  onNextChunk: () => void;
  onStop: () => void;
  onVolumeChange: (vol: number) => void;
  onVolumeCommit: (vol: number) => void;
  onToggleMute: () => void;
  onSpeedChange: (speed: number) => void;
}

export const PlayerDock: React.FC<PlayerDockProps> = ({
  hasQueue,
  isPlaying,
  isLoading,
  isPausedAudio,
  globalPaused,
  chunkIndex,
  chunkCount,
  sourceLabel,
  currentChunkText,
  totalElapsed,
  totalDuration,
  allExact,
  volume,
  muted,
  speed,
  externalPlayback,
  onSeekPreview,
  onSeekCommit,
  onPrevChunk,
  onTogglePlayPause,
  onNextChunk,
  onStop,
  onVolumeChange,
  onVolumeCommit,
  onToggleMute,
  onSpeedChange,
}) => {
  const ext = !hasQueue && externalPlayback?.active ? externalPlayback : null;
  const statusText = isLoading
    ? "合成中"
    : isPlaying && !isPausedAudio
      ? "朗读中"
      : hasQueue
        ? "已暂停"
        : ext
          ? globalPaused
            ? "悬浮栏暂停"
            : "悬浮栏朗读"
          : "就绪";

  const snippetText =
    hasQueue && currentChunkText
      ? `${sourceLabel ? `[${sourceLabel}] ` : ""}${currentChunkText}`
      : ext?.chunk_text
        ? `${ext.source ? `[${ext.source}] ` : "[悬浮栏] "}${ext.chunk_text}`
        : "点击任意消息、文档段落或划选 Alt+→ 开始朗读";

  const counterText = hasQueue
    ? `第 ${chunkIndex + 1}/${chunkCount} 段`
    : ext && ext.chunk_count > 0
      ? `第 ${ext.chunk_index + 1}/${ext.chunk_count} 段`
      : "0 / 0";

  const activeWave = (isPlaying && !isPausedAudio) || Boolean(ext && !globalPaused);

  return (
    <footer className="shrink-0 border-t border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2.5 py-2 flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2 min-w-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <SoundWave active={activeWave} />
          <span className="shrink-0 text-[11px] font-semibold text-[var(--vr-accent)]">{statusText}</span>
          <span className="truncate text-[11.5px] text-[var(--vr-fg-2)]">{snippetText}</span>
        </div>
        <span className="shrink-0 text-[10.5px] text-[var(--vr-fg-2)] tabular-nums">{counterText}</span>
      </div>

      <div className="flex items-center gap-1.5 min-w-0">
        <span className="min-w-[30px] shrink-0 text-[10.5px] tabular-nums text-[var(--vr-fg-2)]">
          {formatTime(totalElapsed)}
        </span>
        <RadixSlider
          className="flex-1 min-w-[40px]"
          value={totalElapsed}
          max={totalDuration > 0 ? totalDuration : 1}
          step={0.1}
          disabled={!hasQueue || totalDuration <= 0}
          ariaLabel="朗读进度"
          onValueChange={onSeekPreview}
          onValueCommit={onSeekCommit}
        />
        <span className="min-w-[34px] shrink-0 text-right text-[10.5px] tabular-nums text-[var(--vr-fg-2)]">
          {totalDuration > 0 ? `${allExact ? "" : "~"}${formatTime(totalDuration)}` : "0:00"}
        </span>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex items-center gap-1">
          <Tip label="上一段">
            <button
              type="button"
              disabled={!hasQueue || chunkIndex <= 0}
              onClick={onPrevChunk}
              className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] p-1 text-[var(--vr-fg)] hover:bg-[var(--vr-bg-3)] disabled:opacity-40 cursor-pointer"
            >
              <SkipBack className="w-3.5 h-3.5" />
            </button>
          </Tip>
          <Tip label={isPlaying && !isPausedAudio ? "暂停" : "播放"}>
            <button
              type="button"
              disabled={!hasQueue}
              onClick={onTogglePlayPause}
              className="rounded bg-[var(--vr-accent)] px-2.5 py-1 text-[var(--vr-accent-fg)] hover:opacity-90 disabled:opacity-40 cursor-pointer"
            >
              {isPlaying && !isPausedAudio ? (
                <Pause className="w-3.5 h-3.5 fill-current" />
              ) : (
                <Play className="w-3.5 h-3.5 fill-current" />
              )}
            </button>
          </Tip>
          <Tip label="下一段">
            <button
              type="button"
              disabled={!hasQueue || chunkIndex >= chunkCount - 1}
              onClick={onNextChunk}
              className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] p-1 text-[var(--vr-fg)] hover:bg-[var(--vr-bg-3)] disabled:opacity-40 cursor-pointer"
            >
              <SkipForward className="w-3.5 h-3.5" />
            </button>
          </Tip>
          <Tip label="停止">
            <button
              type="button"
              disabled={!hasQueue && !isLoading}
              onClick={onStop}
              className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] p-1 text-[var(--vr-fg)] hover:bg-[var(--vr-bg-3)] disabled:opacity-40 cursor-pointer"
            >
              <Square className="w-3.5 h-3.5 fill-current" />
            </button>
          </Tip>
        </div>

        <div className="flex items-center gap-1.5">
          <Tip label={muted ? "取消静音" : "静音"}>
            <button
              type="button"
              onClick={onToggleMute}
              className="rounded p-1 text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] hover:text-[var(--vr-fg)] cursor-pointer"
            >
              {muted || volume === 0 ? <VolumeX className="w-3.5 h-3.5" /> : <Volume2 className="w-3.5 h-3.5" />}
            </button>
          </Tip>
          <RadixSlider
            className="w-[54px]"
            value={muted ? 0 : Math.round(volume * 100)}
            max={100}
            step={1}
            ariaLabel="实时音量"
            onValueChange={(v) => onVolumeChange(v / 100)}
            onValueCommit={(v) => onVolumeCommit(v / 100)}
          />
          <span className="min-w-[28px] text-[10.5px] tabular-nums text-[var(--vr-fg-2)]">
            {muted ? "静音" : `${Math.round(volume * 100)}%`}
          </span>
          <select
            value={String(speed)}
            onChange={(e) => onSpeedChange(Number(e.target.value) || 1)}
            title="朗读倍速"
            className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-1 py-0.5 text-[11px] text-[var(--vr-fg)] outline-none cursor-pointer"
          >
            <option value="0.75">0.75x</option>
            <option value="1">1.0x</option>
            <option value="1.25">1.25x</option>
            <option value="1.5">1.5x</option>
            <option value="2">2.0x</option>
          </select>
        </div>
      </div>
    </footer>
  );
};
