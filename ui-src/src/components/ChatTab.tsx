import React, { useMemo, useState } from "react";
import { Crosshair, Lock, Play, RefreshCw, Square } from "lucide-react";
import type { ChatMessage, ExternalPlayback, SessionItem } from "../types";
import { findSpokenSpan, formatReadableDisplay } from "../utils/textSync";
import { RadixSwitch, SoundWave, Tip } from "./ui";
import { SweepText } from "./SweepText";

interface ChatTabProps {
  sessions: SessionItem[];
  selectedSessionKey: string;
  onSelectSession: (key: string) => void;
  onRefreshSessions: () => void;
  messages: ChatMessage[];
  warnings: string[];
  roleFilter: "all" | "assistant" | "user";
  onChangeRoleFilter: (f: "all" | "assistant" | "user") => void;
  isAuxPane: boolean;
  followActiveConversation: boolean;
  onToggleFollow: (val: boolean) => void;
  onReadLatest: () => void;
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
  currentCid: string;
  onRegisterScrollBack: (fn: (() => void) | null) => void;
  hasScrollBack: boolean;
  onTriggerScrollBack: () => void;
}

export const ChatTab: React.FC<ChatTabProps> = ({
  sessions,
  selectedSessionKey,
  onSelectSession,
  onRefreshSessions,
  messages,
  warnings,
  roleFilter,
  onChangeRoleFilter,
  isAuxPane,
  followActiveConversation,
  onToggleFollow,
  onReadLatest,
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
  currentCid,
  onRegisterScrollBack,
  hasScrollBack,
  onTriggerScrollBack,
}) => {
  const [expandedMsgs, setExpandedMsgs] = useState<Set<number>>(new Set());

  const filtered = useMemo(
    () => messages.filter((m) => (roleFilter === "all" ? true : m.role === roleFilter)),
    [messages, roleFilter],
  );

  const ordered = useMemo(() => [...filtered].reverse(), [filtered]);

  const isLocalLive = (isPlaying || isLoading) && localQueue.length > 0;
  const hl = useMemo(() => {
    if (isLocalLive && localQueue[localChunkIndex]) {
      return {
        chunk: localQueue[localChunkIndex],
        sig: `local:${playbackToken}:${localChunkIndex}`,
        itemKey: activeItemKey,
        cid: currentCid,
        isLive: true,
      };
    }
    if (externalPlayback?.active && externalPlayback.chunk_text) {
      return {
        chunk: externalPlayback.chunk_text,
        sig: `ext:${externalPlayback.conversation_id}:${externalPlayback.chunk_index}:${externalPlayback.chunk_text.slice(0, 20)}`,
        itemKey: "",
        cid: externalPlayback.conversation_id || "",
        isLive: false,
      };
    }
    return null;
  }, [isLocalLive, localQueue, localChunkIndex, playbackToken, activeItemKey, currentCid, externalPlayback]);

  const { matchedMsgIdx, matchedSpan } = useMemo(() => {
    if (!hl || (hl.cid && hl.cid !== currentCid)) {
      return { matchedMsgIdx: -1, matchedSpan: null as [number, number] | null };
    }
    if (hl.itemKey.startsWith("msg:")) {
      const idx = Number(hl.itemKey.slice(4));
      const m = messages.find((x) => x.index === idx);
      if (m) {
        return {
          matchedMsgIdx: idx,
          matchedSpan: findSpokenSpan(formatReadableDisplay(m.content), hl.chunk),
        };
      }
      return { matchedMsgIdx: idx, matchedSpan: null };
    }
    for (let i = messages.length - 1; i >= 0; i--) {
      const sp = findSpokenSpan(formatReadableDisplay(messages[i].content), hl.chunk);
      if (sp) {
        return { matchedMsgIdx: messages[i].index, matchedSpan: sp };
      }
    }
    return { matchedMsgIdx: -1, matchedSpan: null };
  }, [hl, currentCid, messages]);

  const toggleExpand = (idx: number) => {
    setExpandedMsgs((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  return (
    <div className="relative flex flex-col gap-2.5 pb-4">
      <div className="flex items-center gap-1.5">
        <select
          value={selectedSessionKey}
          onChange={(e) => onSelectSession(e.target.value)}
          title="选择对话"
          className="min-w-0 flex-1 rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1.5 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
        >
          {sessions.length === 0 ? (
            <option value="">未发现本地对话记录</option>
          ) : (
            sessions.map((s) => (
              <option key={s.key} value={s.key}>
                {s.title} ({s.source})
              </option>
            ))
          )}
        </select>
        <Tip label="刷新当前对话记录">
          <button
            type="button"
            onClick={onRefreshSessions}
            className="inline-flex items-center justify-center rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg-2)] p-1.5 text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] hover:text-[var(--vr-fg)] cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </Tip>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          {(
            [
              ["assistant", "仅 AI"],
              ["all", "全部"],
              ["user", "仅用户"],
            ] as const
          ).map(([val, lbl]) => (
            <button
              key={val}
              type="button"
              onClick={() => onChangeRoleFilter(val)}
              className={`rounded-full border px-2.5 py-0.5 text-[11px] transition-colors cursor-pointer ${
                roleFilter === val
                  ? "border-[var(--vr-accent)] bg-[var(--vr-info-bg)] font-semibold text-[var(--vr-accent)]"
                  : "border-[var(--vr-border)] bg-[var(--vr-bg)] text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)]"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          {isAuxPane ? (
            <Tip label="侧边栏严格锁定当前对话，绝不因其他后台对话运行而跳走">
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2 py-0.5 text-[11px] text-[var(--vr-fg-2)] select-none">
                <Lock className="w-3 h-3 text-[var(--vr-accent)]" />
                锁定本对话
              </span>
            </Tip>
          ) : (
            <label className="inline-flex items-center gap-1.5 text-[11.5px] text-[var(--vr-fg-2)] cursor-pointer select-none">
              <RadixSwitch checked={followActiveConversation} onCheckedChange={onToggleFollow} />
              <span>跟随新发言对话</span>
            </label>
          )}
          <button
            type="button"
            onClick={onReadLatest}
            className="inline-flex items-center gap-1 rounded-md bg-[var(--vr-accent)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
          >
            <Play className="w-3 h-3 fill-current" /> 读最新
          </button>
        </div>
      </div>

      {warnings.length > 0 && (
        <div className="rounded-md bg-[var(--vr-bg-2)] px-2.5 py-1.5 text-[11px] text-[var(--vr-fg-2)]">
          {warnings.join(" ")}
        </div>
      )}

      {ordered.length === 0 ? (
        <div className="py-10 text-center text-[12px] text-[var(--vr-fg-2)]">当前筛选条件下暂无消息</div>
      ) : (
        <div className="flex flex-col gap-2">
          {ordered.map((msg, orderedIdx) => {
            const isLatestCard = orderedIdx === 0;
            const itemKey = `msg:${msg.index}`;
            const isLocalPlaying = activeItemKey === itemKey && (isPlaying || isLoading);
            const isHlActive = msg.index === matchedMsgIdx;
            const isCurrent = isLocalPlaying || isHlActive;
            const expanded = expandedMsgs.has(msg.index) || isCurrent;

            const cleanFull = formatReadableDisplay(msg.content);
            const cleanPreview = formatReadableDisplay(msg.preview);
            const displayTxt = expanded ? cleanFull : cleanPreview;
            const hasMore = cleanFull.length > cleanPreview.length;

            const cardFrameClass = isLatestCard
              ? isCurrent
                ? "border-[var(--vr-accent)] border-l-[3px] border-l-[var(--vr-accent)] bg-[var(--vr-bg-2)] shadow-[0_0_0_1px_var(--vr-accent)]"
                : "border-[var(--vr-accent)]/60 border-l-[3px] border-l-[var(--vr-accent)] bg-[var(--vr-info-bg)]/35"
              : isCurrent
                ? "border-[var(--vr-hist-btn)] border-l-[3px] border-l-[var(--vr-hist-btn)] bg-[var(--vr-bg-2)] shadow-[0_0_0_1px_var(--vr-hist-btn)]"
                : "border-[var(--vr-hist-border)] border-l-[3px] border-l-[var(--vr-hist-btn)] bg-[var(--vr-bg-2)]";

            return (
              <div
                key={msg.index}
                className={`flex flex-col gap-1.5 rounded-lg border p-2.5 transition-colors ${cardFrameClass}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0 text-[11px] text-[var(--vr-fg-2)]">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10.5px] font-semibold ${
                        isLatestCard
                          ? "bg-[var(--vr-info-bg)] text-[var(--vr-accent)]"
                          : "bg-[var(--vr-hist-bg)] text-[var(--vr-hist-fg)]"
                      }`}
                    >
                      {msg.role_label}
                    </span>
                    {isLatestCard && (
                      <span className="rounded-full bg-[var(--vr-accent)] px-1.5 py-0.2 text-[10px] font-semibold text-[var(--vr-accent-fg)]">
                        最新
                      </span>
                    )}
                    <span className="truncate">
                      步骤 {msg.step} · {msg.char_count} 字
                    </span>
                    {isCurrent && <SoundWave active={isPlaying || Boolean(externalPlayback?.active)} />}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      isLocalPlaying
                        ? onStopPlayback()
                        : onReadText(msg.content, `${msg.role_label} · 步骤${msg.step}`, itemKey)
                    }
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium cursor-pointer shrink-0 ${
                      isLocalPlaying
                        ? "border border-[var(--vr-border)] bg-[var(--vr-bg-3)] text-[var(--vr-fg)]"
                        : isLatestCard
                          ? "bg-[var(--vr-accent)] text-[var(--vr-accent-fg)] hover:opacity-90"
                          : "bg-[var(--vr-hist-btn)] text-white hover:opacity-90"
                    }`}
                  >
                    {isLocalPlaying ? (
                      <>
                        <Square className="w-2.5 h-2.5 fill-current" /> 停止
                      </>
                    ) : (
                      <>
                        <Play className="w-2.5 h-2.5 fill-current" /> 朗读
                      </>
                    )}
                  </button>
                </div>

                <div className={expanded ? "" : "max-h-[110px] overflow-hidden"}>
                  <SweepText
                    displayText={displayTxt}
                    activeSpan={isHlActive ? matchedSpan : null}
                    highlightSig={hl?.sig || ""}
                    isLiveSweep={Boolean(hl?.isLive)}
                    audioRef={audioRef}
                    chunkDuration={chunkDuration}
                    isPlaying={isPlaying}
                    onReadFromHere={(rem) =>
                      onReadText(rem, `${msg.role_label} · 步骤${msg.step}`, itemKey)
                    }
                    onRegisterScrollBack={isHlActive ? onRegisterScrollBack : undefined}
                  />
                </div>

                {hasMore && (
                  <div className="flex items-center justify-between pt-0.5">
                    <button
                      type="button"
                      onClick={() => toggleExpand(msg.index)}
                      className={`text-[11px] hover:underline cursor-pointer ${
                        isLatestCard ? "text-[var(--vr-accent)]" : "text-[var(--vr-hist-fg)]"
                      }`}
                    >
                      {expanded ? "收起全文" : "展开全文"}
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {hasScrollBack && (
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
