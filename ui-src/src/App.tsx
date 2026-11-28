import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  App as McpApp,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import * as Tabs from "@radix-ui/react-tabs";
import * as Tooltip from "@radix-ui/react-tooltip";
import {
  AudioLines,
  Bot,
  FileText,
  MessageSquare,
  OctagonX,
  PanelTop,
  Pause,
  Play,
  Settings,
  Type,
  Zap,
} from "lucide-react";
import type {
  AppConfig,
  ChatMessage,
  DirItem,
  DocData,
  ExternalPlayback,
  FailoverStatus,
  GlobalControl,
  ProviderMeta,
  SessionItem,
  SynthResult,
  TabId,
  ToastItem,
} from "./types";
import { base64ToBlob } from "./utils/textSync";
import { Tip, ToastOverlay } from "./components/ui";
import { ChatTab } from "./components/ChatTab";
import { DocTab } from "./components/DocTab";
import { CustomTab } from "./components/CustomTab";
import { SettingsTab } from "./components/SettingsTab";
import { PlayerDock } from "./components/PlayerDock";

const mcpApp = new McpApp({ name: "voice-reader", version: "3.0.0" }, {});

export const App: React.FC = () => {
  const panelIdRef = useRef("panel-" + Math.random().toString(36).slice(2, 8));
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const objectUrlRef = useRef("");
  const playbackTokenRef = useRef(0);
  const prefetchMapRef = useRef<Map<number, Promise<SynthResult>>>(new Map());
  const chunkDurationsRef = useRef<number[]>([]);
  const charsPerSecRef = useRef(5.5);
  const isSeekingRef = useRef(false);
  const isDraggingVolRef = useRef(false);
  const volSaveTimerRef = useRef<number>(0);
  const toastTimerRef = useRef<number>(0);
  const lastStopEpochRef = useRef(0);
  const lastClipboardSeqRef = useRef<number | null>(null);
  const lastTriggerIdRef = useRef("");
  const lastSeenActiveCidRef = useRef("");
  const lastFallbackNotifiedRef = useRef("");
  const isPollingRef = useRef(false);
  const isIntersectingRef = useRef(true);
  const wasVisibleRef = useRef(true);
  const scrollBackFnRef = useRef<(() => void) | null>(null);

  const [initialized, setInitialized] = useState(false);
  const [isAuxPane, setIsAuxPane] = useState(false);
  const [activeTab, setActiveTab] = useState<TabId>("chat");
  const [toast, setToast] = useState<ToastItem | null>(null);

  const [catalog, setCatalog] = useState<ProviderMeta[]>([]);
  const [providerDefaults, setProviderDefaults] = useState<Record<string, Record<string, any>>>({});
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [configured, setConfigured] = useState(false);
  const [failoverStatus, setFailoverStatus] = useState<FailoverStatus | null>(null);
  const [cacheStats, setCacheStats] = useState({ files: 0, bytes: 0 });

  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [selectedSessionKey, setSelectedSessionKey] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatWarnings, setChatWarnings] = useState<string[]>([]);
  const [roleFilter, setRoleFilter] = useState<"all" | "assistant" | "user">("assistant");

  const [pathInput, setPathInput] = useState("");
  const [quickRoots, setQuickRoots] = useState<{ label: string; path: string }[]>([]);
  const [currentDir, setCurrentDir] = useState("");
  const [parentDir, setParentDir] = useState("");
  const [dirItems, setDirItems] = useState<DirItem[]>([]);
  const [currentDoc, setCurrentDoc] = useState<DocData | null>(null);
  const [customText, setCustomText] = useState("");

  const [queue, setQueue] = useState<string[]>([]);
  const [chunkIndex, setChunkIndex] = useState(0);
  const [chunkDuration, setChunkDuration] = useState(0);
  const [chunkSynthSpeed, setChunkSynthSpeed] = useState(1.0);
  const [sourceLabel, setSourceLabel] = useState("");
  const [activeItemKey, setActiveItemKey] = useState("");
  const [isPlaying, setIsPlaying] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isPausedAudio, setIsPausedAudio] = useState(true);
  const [audioTick, setAudioTick] = useState(0);
  const [previewSeekSec, setPreviewSeekSec] = useState<number | null>(null);

  const [volume, setVolume] = useState(1.0);
  const [muted, setMuted] = useState(false);
  const [globalPaused, setGlobalPaused] = useState(false);
  const [bgPlaying, setBgPlaying] = useState(false);
  const [floatingBarRunning, setFloatingBarRunning] = useState(false);
  const [externalPlayback, setExternalPlayback] = useState<ExternalPlayback | null>(null);
  const [hasScrollBack, setHasScrollBack] = useState(false);

  // Refs synced to latest state for async timers/callbacks
  const configRef = useRef(config);
  const configuredRef = useRef(configured);
  const selectedKeyRef = useRef(selectedSessionKey);
  const sessionsRef = useRef(sessions);
  const queueRef = useRef(queue);
  const chunkIndexRef = useRef(chunkIndex);
  const isPlayingRef = useRef(isPlaying);
  const isLoadingRef = useRef(isLoading);
  const bgPlayingRef = useRef(bgPlaying);
  const globalPausedRef = useRef(globalPaused);
  const isAuxPaneRef = useRef(isAuxPane);
  const initializedRef = useRef(initialized);

  configRef.current = config;
  configuredRef.current = configured;
  selectedKeyRef.current = selectedSessionKey;
  sessionsRef.current = sessions;
  queueRef.current = queue;
  chunkIndexRef.current = chunkIndex;
  isPlayingRef.current = isPlaying;
  isLoadingRef.current = isLoading;
  bgPlayingRef.current = bgPlaying;
  globalPausedRef.current = globalPaused;
  isAuxPaneRef.current = isAuxPane;
  initializedRef.current = initialized;

  const getCidFromKey = useCallback((key: string, sessList = sessionsRef.current) => {
    if (!key) return "";
    const hit = sessList.find((s) => s.key === key);
    return hit ? hit.id : key.replace(/^(?:app|ide):/, "");
  }, []);

  const currentCid = useMemo(() => getCidFromKey(selectedSessionKey, sessions), [selectedSessionKey, sessions, getCidFromKey]);

  const showToast = useCallback(
    (text: string, isError = false, actionLabel?: string, onAction?: () => void) => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
      setToast({ id: Date.now(), text, isError, actionLabel, onAction });
      toastTimerRef.current = window.setTimeout(() => {
        setToast(null);
      }, isError ? 6000 : 3000);
    },
    [],
  );

  const callTool = useCallback(async <T = any>(name: string, args: Record<string, any> = {}): Promise<T> => {
    const res = await mcpApp.callServerTool({ name, arguments: args });
    if (res.isError) {
      const errText = (res.content || [])
        .map((c: any) => c.text || "")
        .join("\n")
        .trim();
      throw new Error(errText || `工具 ${name} 调用失败`);
    }
    if (res.structuredContent !== undefined) return res.structuredContent as T;
    const raw = ((res.content || [])[0] as any)?.text;
    return raw ? (JSON.parse(raw) as T) : ({} as T);
  }, []);

  const revokeAudioUrl = useCallback(() => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = "";
    }
  }, []);

  const stopPlayback = useCallback(() => {
    playbackTokenRef.current += 1;
    const aud = audioRef.current;
    if (aud) {
      aud.pause();
      aud.removeAttribute("src");
      aud.load();
    }
    revokeAudioUrl();
    prefetchMapRef.current.clear();
    chunkDurationsRef.current = [];
    isSeekingRef.current = false;
    setPreviewSeekSec(null);
    setQueue([]);
    setChunkIndex(0);
    setChunkDuration(0);
    setActiveItemKey("");
    setIsPlaying(false);
    setIsLoading(false);
    setIsPausedAudio(true);
    setAudioTick((t) => t + 1);
  }, [revokeAudioUrl]);

  const applyGlobalControlState = useCallback(
    (gc?: GlobalControl | null) => {
      if (!gc) return;
      if (gc.stop_epoch > lastStopEpochRef.current) {
        lastStopEpochRef.current = gc.stop_epoch;
        if (queueRef.current.length > 0 || isPlayingRef.current || isLoadingRef.current) {
          stopPlayback();
        }
      }
      const prevPaused = globalPausedRef.current;
      const nextPaused = Boolean(gc.paused);
      setGlobalPaused(nextPaused);

      const aud = audioRef.current;
      if (aud && queueRef.current.length > 0) {
        if (nextPaused && !aud.paused) {
          aud.pause();
        } else if (!nextPaused && prevPaused && aud.paused) {
          void aud.play();
        }
      }
      if (!isDraggingVolRef.current && volSaveTimerRef.current === 0) {
        const vol = Number.isFinite(gc.volume) ? gc.volume : 1.0;
        const mut = Boolean(gc.muted);
        setVolume(vol);
        setMuted(mut);
        if (aud) {
          aud.volume = Math.max(0, Math.min(1, vol));
          aud.muted = mut;
        }
      }
    },
    [stopPlayback],
  );

  const loadMessages = useCallback(
    async (key: string) => {
      if (!key) return;
      try {
        const data = await callTool<{ messages: ChatMessage[]; warnings: string[] }>("reader_get_messages", { key });
        setMessages(data.messages || []);
        setChatWarnings(data.warnings || []);
      } catch (err: any) {
        showToast(err?.message || "读取对话消息失败", true);
      }
    },
    [callTool, showToast],
  );

  const loadSessions = useCallback(
    async (preferredKey?: string) => {
      const res = await callTool<{ sessions: SessionItem[] }>("reader_list_conversations", { limit: 50 });
      const list = res.sessions || [];
      setSessions(list);
      if (list.length === 0) {
        setSelectedSessionKey("");
        setMessages([]);
        return "";
      }
      const nextKey =
        (preferredKey && list.some((s) => s.key === preferredKey) && preferredKey) ||
        (selectedKeyRef.current && list.some((s) => s.key === selectedKeyRef.current) && selectedKeyRef.current) ||
        list[0].key;
      setSelectedSessionKey(nextKey);
      await loadMessages(nextKey);
      return nextKey;
    },
    [callTool, loadMessages],
  );

  const focusConversationById = useCallback(
    async (cid: string): Promise<boolean> => {
      if (!cid) return false;
      let match = sessionsRef.current.find((s) => s.id === cid);
      if (!match) {
        await loadSessions();
        match = sessionsRef.current.find((s) => s.id === cid);
      }
      if (match) {
        const switched = selectedKeyRef.current !== match.key;
        if (switched) {
          stopPlayback();
          setSelectedSessionKey(match.key);
        }
        await loadMessages(match.key);
        return switched;
      }
      return false;
    },
    [loadMessages, loadSessions, stopPlayback],
  );

  const browseDir = useCallback(
    async (dirPath?: string) => {
      try {
        const res = await callTool<{ path: string; parent: string; items: DirItem[] }>("reader_list_directory", {
          dir_path: dirPath || "",
        });
        setCurrentDir(res.path);
        setParentDir(res.parent);
        setDirItems(res.items || []);
        setPathInput(res.path);
        setCurrentDoc(null);
      } catch (err: any) {
        showToast(err?.message || "读取目录失败", true);
      }
    },
    [callTool, showToast],
  );

  const openDocFile = useCallback(
    async (filePath: string) => {
      try {
        const doc = await callTool<DocData>("reader_read_document", { file_path: filePath });
        setCurrentDoc(doc);
        setPathInput(doc.path);
      } catch (err: any) {
        showToast(err?.message || "读取文档失败", true);
      }
    },
    [callTool, showToast],
  );

  const updateCharsPerSec = useCallback(() => {
    let chars = 0;
    let secs = 0;
    const q = queueRef.current;
    for (let i = 0; i < q.length; i++) {
      const d = chunkDurationsRef.current[i];
      if (d && d > 0.2) {
        chars += q[i]?.length || 0;
        secs += d;
      }
    }
    if (secs > 0.3 && chars > 0) {
      charsPerSecRef.current = Math.max(2.5, Math.min(12.0, chars / secs));
    }
  }, []);

  const fetchChunk = useCallback(
    (idx: number, token: number): Promise<SynthResult> => {
      const map = prefetchMapRef.current;
      if (map.has(idx)) return map.get(idx)!;
      const speed = configRef.current?.speed ?? 1.0;
      const p = callTool<SynthResult>("reader_synthesize_chunk", {
        text: queueRef.current[idx],
        speed,
      })
        .then((res) => {
          if (token === playbackTokenRef.current && res.duration_sec) {
            chunkDurationsRef.current[idx] = Number(res.duration_sec);
            updateCharsPerSec();
            setAudioTick((t) => t + 1);
          }
          return res;
        })
        .catch((err) => {
          if (token === playbackTokenRef.current) map.delete(idx);
          throw err;
        });
      map.set(idx, p);
      return p;
    },
    [callTool, updateCharsPerSec],
  );

  const resetFailover = useCallback(async () => {
    const res = await callTool<{ failover_status: FailoverStatus }>("reader_reset_failover");
    setFailoverStatus(res.failover_status);
    lastFallbackNotifiedRef.current = "";
    showToast("已重置冷却状态，下次朗读将优先使用主 API。");
  }, [callTool, showToast]);

  const playChunkAt = useCallback(
    async (idx: number, token: number, startOffsetSec = 0) => {
      if (token !== playbackTokenRef.current) return;
      if (idx < 0 || idx >= queueRef.current.length) {
        stopPlayback();
        return;
      }
      setChunkIndex(idx);
      setChunkDuration(chunkDurationsRef.current[idx] || 0);
      setIsLoading(true);
      setIsPlaying(true);
      setAudioTick((t) => t + 1);

      if (idx + 1 < queueRef.current.length) fetchChunk(idx + 1, token).catch(() => {});
      if (idx + 2 < queueRef.current.length) fetchChunk(idx + 2, token).catch(() => {});

      try {
        const synthSpeed = configRef.current?.speed ?? 1.0;
        const res = await fetchChunk(idx, token);
        if (token !== playbackTokenRef.current) return;

        if (res.failover_status) setFailoverStatus(res.failover_status);
        if (res.is_fallback && lastFallbackNotifiedRef.current !== res.profile_id) {
          lastFallbackNotifiedRef.current = res.profile_id;
          showToast(
            `主 API 额度/调用受限，已自动切至副 API「${res.profile_name}」接力朗读。`,
            false,
            "恢复主 API",
            () => void resetFailover(),
          );
        }

        revokeAudioUrl();
        const dur = Number(res.duration_sec || 0);
        if (dur > 0) {
          chunkDurationsRef.current[idx] = dur;
          updateCharsPerSec();
        }
        setChunkDuration(dur);

        const blob = base64ToBlob(res.audio_base64, res.mime_type || "audio/mpeg");
        objectUrlRef.current = URL.createObjectURL(blob);
        const nativeSpd = res.native_speed || synthSpeed;
        setChunkSynthSpeed(nativeSpd);

        const aud = audioRef.current;
        if (!aud) return;
        aud.src = objectUrlRef.current;
        aud.playbackRate = (configRef.current?.speed ?? 1.0) / nativeSpd;
        setIsLoading(false);
        await aud.play();
        if (startOffsetSec > 0.05) {
          const cap = (Number.isFinite(aud.duration) && aud.duration > 0 ? aud.duration : dur) || startOffsetSec;
          aud.currentTime = Math.max(0, Math.min(startOffsetSec, cap - 0.1));
        }
        setIsPausedAudio(aud.paused);
        setAudioTick((t) => t + 1);
      } catch (err: any) {
        if (token !== playbackTokenRef.current) return;
        setIsLoading(false);
        setIsPlaying(false);
        showToast(err?.message || "语音合成失败", true, "检查配置", () => setActiveTab("settings"));
      }
    },
    [fetchChunk, resetFailover, revokeAudioUrl, showToast, stopPlayback, updateCharsPerSec],
  );

  const startReadingText = useCallback(
    async (rawText: string, label: string, itemKey: string) => {
      if (!configuredRef.current) {
        showToast("尚未配置可用的 TTS API 密钥，请先填写主 API 配置。", true, "去配置", () =>
          setActiveTab("settings"),
        );
        return;
      }
      const trimmed = rawText.trim();
      if (!trimmed) {
        showToast("选中内容为空，无法朗读。", true);
        return;
      }
      if (bgPlayingRef.current) {
        await callTool("reader_stop_background").catch(() => {});
        setBgPlaying(false);
      }
      if (globalPausedRef.current) {
        const r = await callTool<{ global_control: GlobalControl }>("reader_global_control", {
          action: "resume",
        }).catch(() => null);
        if (r?.global_control) applyGlobalControlState(r.global_control);
      }

      const token = playbackTokenRef.current + 1;
      stopPlayback();
      playbackTokenRef.current = token;
      setSourceLabel(label);
      setActiveItemKey(itemKey);
      setIsLoading(true);

      try {
        const cid = getCidFromKey(selectedKeyRef.current);
        const prep = await callTool<{ chunks: string[]; global_control?: GlobalControl | null }>(
          "reader_prepare_chunks",
          {
            text: trimmed,
            source: label,
            conversation_id: cid,
            claim_audio: true,
          },
        );
        if (token !== playbackTokenRef.current) return;
        if (prep.global_control) {
          lastStopEpochRef.current = Math.max(lastStopEpochRef.current, prep.global_control.stop_epoch || 0);
          applyGlobalControlState(prep.global_control);
        }
        if (!prep.chunks || prep.chunks.length === 0) {
          stopPlayback();
          showToast("过滤思考块与代码后无可读正文。", true);
          return;
        }
        queueRef.current = prep.chunks;
        setQueue(prep.chunks);
        await playChunkAt(0, token);
      } catch (err: any) {
        if (token !== playbackTokenRef.current) return;
        stopPlayback();
        showToast(err?.message || "文本分段失败", true);
      }
    },
    [applyGlobalControlState, callTool, getCidFromKey, playChunkAt, showToast, stopPlayback],
  );

  const isPanelActuallyVisible = useCallback(
    () => !document.hidden && window.innerWidth > 20 && window.innerHeight > 20 && isIntersectingRef.current,
    [],
  );

  const pollLiveState = useCallback(
    async (claimFocus = false) => {
      if (!isPanelActuallyVisible() || isPollingRef.current || !initializedRef.current || !configRef.current) return;
      isPollingRef.current = true;
      let needRefocusPoll = false;
      try {
        const cid = getCidFromKey(selectedKeyRef.current);
        const res = await callTool<{
          active_conversation_id: string;
          pending_trigger: { trigger_id: string; conversation_id: string; step: any; text: string } | null;
          clipboard_seq: number;
          clipboard_text: string;
          failover_status: FailoverStatus;
          bg_playing: boolean;
          floating_bar_running: boolean;
          external_playback?: ExternalPlayback | null;
          global_control: GlobalControl;
        }>("reader_poll_live_state", {
          selected_conversation_id: cid,
          panel_id: panelIdRef.current,
          last_clipboard_seq: lastClipboardSeqRef.current,
          last_trigger_id: lastTriggerIdRef.current,
          check_clipboard: Boolean(configRef.current.copy_auto_read),
          is_visible: isPanelActuallyVisible(),
          claim_focus: claimFocus,
        });

        lastClipboardSeqRef.current = res.clipboard_seq;
        setFailoverStatus(res.failover_status);
        setBgPlaying(res.bg_playing);
        setFloatingBarRunning(Boolean(res.floating_bar_running));
        setExternalPlayback(res.external_playback || null);
        applyGlobalControlState(res.global_control);

        if (res.clipboard_text && configRef.current.copy_auto_read) {
          void startReadingText(res.clipboard_text, "复制即读", "clipboard");
        }

        const liveCid = getCidFromKey(selectedKeyRef.current);
        if (
          res.pending_trigger &&
          res.pending_trigger.trigger_id !== lastTriggerIdRef.current &&
          res.pending_trigger.conversation_id === liveCid &&
          (configRef.current.auto_read_conversation_ids || []).includes(res.pending_trigger.conversation_id)
        ) {
          lastTriggerIdRef.current = res.pending_trigger.trigger_id;
          await loadMessages(selectedKeyRef.current);
          void startReadingText(
            res.pending_trigger.text,
            `自动朗读 · 步骤${res.pending_trigger.step ?? "?"}`,
            "auto",
          );
        } else if (res.active_conversation_id && res.active_conversation_id !== lastSeenActiveCidRef.current) {
          lastSeenActiveCidRef.current = res.active_conversation_id;
          if (res.active_conversation_id !== liveCid) {
            stopPlayback();
            if (!isAuxPaneRef.current && configRef.current.follow_active_conversation) {
              const switched = await focusConversationById(res.active_conversation_id);
              if (switched) needRefocusPoll = true;
            }
          }
        }
      } catch {
        // Ignore transient poll errors
      } finally {
        isPollingRef.current = false;
      }
      if (needRefocusPoll && isPanelActuallyVisible()) {
        void pollLiveState(true);
      }
    },
    [
      applyGlobalControlState,
      callTool,
      focusConversationById,
      getCidFromKey,
      isPanelActuallyVisible,
      loadMessages,
      startReadingText,
      stopPlayback,
    ],
  );

  const applyLaunchParams = useCallback(
    async (params: Record<string, any> | null) => {
      if (!params || !initializedRef.current) return;
      if (params.tab && ["chat", "doc", "custom", "settings"].includes(params.tab)) {
        setActiveTab(params.tab);
      }
      if (params.conversation_key) {
        await loadSessions(params.conversation_key);
      }
      if (params.file_path) {
        setActiveTab("doc");
        await openDocFile(params.file_path);
      }
      if (params.text) {
        setActiveTab("custom");
        setCustomText(params.text);
      }
    },
    [loadSessions, openDocFile],
  );

  useEffect(() => {
    let pendingLaunch: Record<string, any> | null = null;

    mcpApp.ontoolinput = ({ arguments: args }: any) => {
      if (args) {
        pendingLaunch = args;
        if (initializedRef.current) void applyLaunchParams(args);
      }
    };
    mcpApp.ontoolresult = (result: any) => {
      const sc = result?.structuredContent;
      if (sc) {
        pendingLaunch = sc;
        if (initializedRef.current) void applyLaunchParams(sc);
      }
    };
    mcpApp.onhostcontextchanged = (ctx: any) => {
      if (ctx?.theme) applyDocumentTheme(ctx.theme);
      if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    };

    const init = async () => {
      await mcpApp.connect();
      const ctx = mcpApp.getHostContext();
      if (ctx?.theme) applyDocumentTheme(ctx.theme);
      if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);

      const caps: any = mcpApp.getHostCapabilities() || {};
      const aux = Boolean(caps.message || caps.updateModelContext);
      setIsAuxPane(aux);
      isAuxPaneRef.current = aux;

      const cfgData = await callTool<{
        config: AppConfig;
        catalog: ProviderMeta[];
        provider_defaults: Record<string, Record<string, any>>;
        cache: { files: number; bytes: number };
        configured: boolean;
        failover_status: FailoverStatus;
      }>("reader_get_config");

      setConfig(cfgData.config);
      configRef.current = cfgData.config;
      setCatalog(cfgData.catalog);
      setProviderDefaults(cfgData.provider_defaults);
      setCacheStats(cfgData.cache);
      setConfigured(cfgData.configured);
      configuredRef.current = cfgData.configured;
      setFailoverStatus(cfgData.failover_status);
      setRoleFilter(cfgData.config.default_role_filter || "assistant");

      const initVol = Number.isFinite(cfgData.config.volume) ? cfgData.config.volume : 1.0;
      const initMuted = Boolean(cfgData.config.muted);
      setVolume(initVol);
      setMuted(initMuted);
      if (audioRef.current) {
        audioRef.current.volume = initVol;
        audioRef.current.muted = initMuted;
      }

      const [, rootsRes] = await Promise.all([
        loadSessions(),
        callTool<{ roots: { label: string; path: string }[] }>("reader_get_quick_roots"),
        browseDir(cfgData.config.last_doc_dir || ""),
      ]);
      setQuickRoots(rootsRes.roots || []);

      const initCid = getCidFromKey(selectedKeyRef.current);
      const initLive = await callTool<{
        active_conversation_id: string;
        clipboard_seq: number;
        bg_playing: boolean;
        floating_bar_running: boolean;
        global_control: GlobalControl;
      }>("reader_poll_live_state", {
        selected_conversation_id: initCid,
        panel_id: panelIdRef.current,
        check_clipboard: false,
        is_visible: isPanelActuallyVisible(),
        claim_focus: true,
      });

      lastClipboardSeqRef.current = initLive.clipboard_seq;
      setBgPlaying(initLive.bg_playing);
      setFloatingBarRunning(Boolean(initLive.floating_bar_running));
      if (initLive.global_control) {
        lastStopEpochRef.current = initLive.global_control.stop_epoch || 0;
        applyGlobalControlState(initLive.global_control);
      }
      if (initLive.active_conversation_id) {
        lastSeenActiveCidRef.current = initLive.active_conversation_id;
        if (!pendingLaunch?.conversation_key) {
          await focusConversationById(initLive.active_conversation_id);
        }
      }

      setInitialized(true);
      initializedRef.current = true;
      if (isPanelActuallyVisible()) void pollLiveState(true);

      if (pendingLaunch) {
        await applyLaunchParams(pendingLaunch);
      } else if (!cfgData.configured) {
        showToast("请先在「配置」页填写主 API 密钥（可同时添加副 API 续力）。", false, "去配置", () =>
          setActiveTab("settings"),
        );
      }
    };

    void init().catch((err) => {
      showToast(`面板初始化失败：${err?.message || String(err)}`, true);
    });

    const handleVis = () => {
      const vis = isPanelActuallyVisible();
      if (vis === wasVisibleRef.current) return;
      wasVisibleRef.current = vis;
      if (!vis) {
        stopPlayback();
        void callTool("reader_poll_live_state", {
          selected_conversation_id: getCidFromKey(selectedKeyRef.current),
          panel_id: panelIdRef.current,
          check_clipboard: false,
          is_visible: false,
        }).catch(() => {});
      } else if (initializedRef.current) {
        if (selectedKeyRef.current) void loadMessages(selectedKeyRef.current);
        void pollLiveState(true);
      }
    };

    wasVisibleRef.current = isPanelActuallyVisible();
    document.addEventListener("visibilitychange", handleVis);
    window.addEventListener("resize", handleVis);
    window.addEventListener("pagehide", stopPlayback);

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(handleVis) : null;
    ro?.observe(document.documentElement);

    const io =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            (entries) => {
              if (entries.length > 0) {
                isIntersectingRef.current = entries[0].isIntersecting && entries[0].intersectionRatio > 0;
                handleVis();
              }
            },
            { threshold: [0, 0.05] },
          )
        : null;
    io?.observe(document.documentElement);

    const timer = window.setInterval(() => void pollLiveState(false), 700);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", handleVis);
      window.removeEventListener("resize", handleVis);
      window.removeEventListener("pagehide", stopPlayback);
      ro?.disconnect();
      io?.disconnect();
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const saveConfigUpdate = useCallback(
    async (patch: Partial<AppConfig>, msg?: string) => {
      const saved = await callTool<{
        config: AppConfig;
        configured: boolean;
        cache: { files: number; bytes: number };
        failover_status: FailoverStatus;
      }>("reader_save_config", { config: patch });
      setConfig(saved.config);
      configRef.current = saved.config;
      setConfigured(saved.configured);
      configuredRef.current = saved.configured;
      setCacheStats(saved.cache);
      setFailoverStatus(saved.failover_status);
      if (msg) showToast(msg);
    },
    [callTool, showToast],
  );

  const scheduleVolumeSave = useCallback(
    (vol: number, mut: boolean) => {
      if (volSaveTimerRef.current) window.clearTimeout(volSaveTimerRef.current);
      volSaveTimerRef.current = window.setTimeout(async () => {
        volSaveTimerRef.current = 0;
        isDraggingVolRef.current = false;
        await callTool("reader_global_control", {
          action: "set_volume",
          volume: vol,
          muted: mut,
        }).catch(() => {});
      }, 140);
    },
    [callTool],
  );

  // Total duration metrics computed from chunks
  const metrics = useMemo(() => {
    const offsets: number[] = [];
    let acc = 0;
    let allExact = queue.length > 0;
    const aud = audioRef.current;
    const rawAudDur = aud && Number.isFinite(aud.duration) && aud.duration > 0 ? aud.duration : 0;

    const curExact =
      chunkDuration > 0
        ? rawAudDur <= 0 || rawAudDur < chunkDuration * 0.9
          ? Math.max(rawAudDur, chunkDuration)
          : rawAudDur
        : rawAudDur;

    for (let i = 0; i < queue.length; i++) {
      offsets.push(acc);
      let d = 0;
      if (i === chunkIndex && curExact > 0) {
        d = curExact;
      } else if ((chunkDurationsRef.current[i] || 0) > 0) {
        d = chunkDurationsRef.current[i];
      } else {
        allExact = false;
        d = Math.max(1.2, (queue[i]?.length || 12) / (charsPerSecRef.current || 5.5));
      }
      acc += d;
    }

    const curChunkDur =
      queue.length > 0
        ? chunkIndex === chunkIndex && curExact > 0
          ? curExact
          : chunkDurationsRef.current[chunkIndex] || Math.max(1.2, (queue[chunkIndex]?.length || 12) / charsPerSecRef.current)
        : 0;
    const rawCur = aud && Number.isFinite(aud.currentTime) && aud.currentTime >= 0 ? aud.currentTime : 0;
    const elapsed = (offsets[chunkIndex] || 0) + Math.min(rawCur, curChunkDur);

    return {
      totalElapsed: previewSeekSec !== null ? previewSeekSec : elapsed,
      totalDuration: acc,
      chunkOffsets: offsets,
      allExact,
      curChunkDur,
    };
  }, [queue, chunkIndex, chunkDuration, audioTick, previewSeekSec]);

  const effectiveProfileName =
    failoverStatus?.current_effective_profile_name ||
    config?.profiles.find((p) => p.id === config.primary_profile_id)?.name ||
    config?.profiles[0]?.name ||
    "未配置";

  const convAutoOn = Boolean(currentCid && config?.auto_read_conversation_ids.includes(currentCid));

  const registerScrollBack = useCallback((fn: (() => void) | null) => {
    scrollBackFnRef.current = fn;
    setHasScrollBack(Boolean(fn));
  }, []);

  return (
    <Tooltip.Provider>
      <div className="flex h-screen min-h-[440px] flex-col overflow-hidden bg-[var(--vr-bg)] text-[var(--vr-fg)]">
        <audio
          ref={audioRef}
          onTimeUpdate={() => setAudioTick((t) => t + 1)}
          onDurationChange={() => setAudioTick((t) => t + 1)}
          onLoadedMetadata={() => setAudioTick((t) => t + 1)}
          onPlay={() => {
            setIsPausedAudio(false);
            setAudioTick((t) => t + 1);
          }}
          onPause={() => {
            setIsPausedAudio(true);
            setAudioTick((t) => t + 1);
          }}
          onEnded={() => {
            const token = playbackTokenRef.current;
            if (chunkIndexRef.current + 1 < queueRef.current.length) {
              void playChunkAt(chunkIndexRef.current + 1, token);
            } else {
              stopPlayback();
            }
          }}
        />

        <Tabs.Root
          value={activeTab}
          onValueChange={(v) => setActiveTab(v as TabId)}
          className="flex flex-1 min-h-0 flex-col"
        >
          {/* Streamlined 2-row Header */}
          <header className="shrink-0 border-b border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2.5 py-1.5 flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex items-center gap-1.5 min-w-0">
                <AudioLines className="w-4 h-4 text-[var(--vr-accent)] shrink-0" />
                <span className="truncate max-w-[140px] rounded-full bg-[var(--vr-info-bg)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--vr-accent)]">
                  {!configured
                    ? `${effectiveProfileName} · 未配密钥`
                    : failoverStatus?.active_fallback
                      ? `⚡ ${effectiveProfileName}`
                      : effectiveProfileName}
                </span>
              </div>

              <Tabs.List className="flex items-center gap-0.5" aria-label="功能切换">
                {(
                  [
                    ["chat", "对话", MessageSquare],
                    ["doc", "文档", FileText],
                    ["custom", "文本", Type],
                    ["settings", "配置", Settings],
                  ] as const
                ).map(([id, lbl, Icon]) => (
                  <Tabs.Trigger
                    key={id}
                    value={id}
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px] transition-colors cursor-pointer ${
                      activeTab === id
                        ? "border-[var(--vr-border)] bg-[var(--vr-bg)] font-semibold text-[var(--vr-fg)]"
                        : "border-transparent text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] hover:text-[var(--vr-fg)]"
                    }`}
                  >
                    <Icon className="w-3 h-3" />
                    <span>{lbl}</span>
                  </Tabs.Trigger>
                ))}
              </Tabs.List>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <Tip label="仅对当前对话开启自动朗读，其他对话不会串音">
                  <button
                    type="button"
                    onClick={async () => {
                      if (!config) return;
                      if (!currentCid) {
                        showToast("请先在下方选择一个对话。", true);
                        return;
                      }
                      const next = !convAutoOn;
                      if (next && !configured) {
                        showToast("请先配置主 API 密钥再开启自动朗读。", true, "去配置", () =>
                          setActiveTab("settings"),
                        );
                        return;
                      }
                      const res = await callTool<{ config: AppConfig }>("reader_toggle_conv_auto_read", {
                        conversation_id: currentCid,
                        enabled: next,
                      });
                      setConfig(res.config);
                      configRef.current = res.config;
                      const title = sessions.find((s) => s.key === selectedSessionKey)?.title || currentCid;
                      showToast(
                        next
                          ? `已为对话「${title}」开启自动朗读（其他对话保持隔离）。`
                          : `已关闭对话「${title}」的自动朗读。`,
                      );
                    }}
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] transition-colors cursor-pointer ${
                      convAutoOn
                        ? "border-[var(--vr-accent)] bg-[var(--vr-info-bg)] font-semibold text-[var(--vr-accent)]"
                        : "border-[var(--vr-border)] bg-[var(--vr-bg)] text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)]"
                    }`}
                  >
                    <Bot className="w-3 h-3" />
                    <span>{convAutoOn ? "自动朗读：开" : "本对话自动朗读"}</span>
                  </button>
                </Tip>

                <Tip label="启停桌面置顶悬浮栏（Alt+→ 划选 / Alt+← 暂停 / Alt+↓ 停止）">
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const res = await callTool<{ running: boolean }>("reader_floating_bar", {
                          action: floatingBarRunning ? "stop" : "start",
                        });
                        setFloatingBarRunning(Boolean(res.running));
                        const hkSel = config?.hotkeys?.read_selection || "Alt+Right";
                        showToast(
                          res.running
                            ? `已启动桌面置顶悬浮栏（划选文本后按 ${hkSel} 即可朗读）。`
                            : "已关闭桌面悬浮栏。",
                        );
                      } catch (err: any) {
                        showToast(err?.message || "操作悬浮栏失败", true);
                      }
                    }}
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] transition-colors cursor-pointer ${
                      floatingBarRunning
                        ? "border-[var(--vr-accent)] bg-[var(--vr-info-bg)] font-semibold text-[var(--vr-accent)]"
                        : "border-[var(--vr-border)] bg-[var(--vr-bg)] text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)]"
                    }`}
                  >
                    <PanelTop className="w-3 h-3" />
                    <span>{floatingBarRunning ? "悬浮栏：开" : "打开悬浮栏"}</span>
                  </button>
                </Tip>

                {failoverStatus?.active_fallback && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[var(--vr-warn-bg)] px-2 py-0.5 text-[10.5px] font-semibold text-[var(--vr-warn-fg)]">
                    <Zap className="w-3 h-3" />
                    <span>续力：{failoverStatus.current_effective_profile_name}</span>
                    <button
                      type="button"
                      onClick={() => void resetFailover()}
                      className="underline hover:opacity-80 cursor-pointer"
                    >
                      恢复主API
                    </button>
                  </span>
                )}
              </div>

              <div className="flex items-center gap-1">
                <Tip label="全局暂停或继续所有对话及悬浮栏朗读 (Alt+←)">
                  <button
                    type="button"
                    onClick={async () => {
                      const res = await callTool<{ global_control: GlobalControl }>("reader_global_control", {
                        action: "toggle_pause",
                      });
                      applyGlobalControlState(res.global_control);
                    }}
                    className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] cursor-pointer ${
                      globalPaused
                        ? "border-[var(--vr-warn-fg)] bg-[var(--vr-warn-bg)] font-semibold text-[var(--vr-warn-fg)]"
                        : "border-[var(--vr-border)] bg-[var(--vr-bg)] text-[var(--vr-fg)] hover:bg-[var(--vr-bg-3)]"
                    }`}
                  >
                    {globalPaused ? <Play className="w-3 h-3 fill-current" /> : <Pause className="w-3 h-3" />}
                    <span>{globalPaused ? "继续" : "全局暂停"}</span>
                  </button>
                </Tip>
                <Tip label="立即停止所有对话面板、悬浮栏与待播队列 (Alt+↓)">
                  <button
                    type="button"
                    onClick={async () => {
                      stopPlayback();
                      const res = await callTool<{ global_control: GlobalControl; bg_playing: boolean }>(
                        "reader_global_control",
                        { action: "stop_all" },
                      );
                      setBgPlaying(res.bg_playing);
                      setExternalPlayback(null);
                      lastStopEpochRef.current = res.global_control.stop_epoch;
                      applyGlobalControlState(res.global_control);
                      showToast("已全局停止所有朗读与后台音频。");
                    }}
                    className="inline-flex items-center gap-1 rounded border border-[var(--vr-danger-fg)]/60 bg-[var(--vr-danger-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--vr-danger-fg)] hover:opacity-90 cursor-pointer"
                  >
                    <OctagonX className="w-3 h-3" />
                    <span>全部停止</span>
                  </button>
                </Tip>
              </div>
            </div>
          </header>

          {/* Main Tab Content */}
          <main className="flex-1 min-h-0 overflow-y-auto px-2.5 py-2.5">
            <Tabs.Content value="chat" className="outline-none">
              <ChatTab
                sessions={sessions}
                selectedSessionKey={selectedSessionKey}
                onSelectSession={(nextKey) => {
                  if (nextKey !== selectedSessionKey) {
                    stopPlayback();
                    setSelectedSessionKey(nextKey);
                  }
                  void loadMessages(nextKey).then(() => pollLiveState(true));
                }}
                onRefreshSessions={() => void loadSessions(selectedSessionKey)}
                messages={messages}
                warnings={chatWarnings}
                roleFilter={roleFilter}
                onChangeRoleFilter={setRoleFilter}
                isAuxPane={isAuxPane}
                followActiveConversation={Boolean(config?.follow_active_conversation)}
                onToggleFollow={(val) => void saveConfigUpdate({ follow_active_conversation: val })}
                onReadLatest={() => {
                  const latest = [...messages].reverse().find((m) => m.role === "assistant") || messages[messages.length - 1];
                  if (!latest) {
                    showToast("当前对话暂无可朗读消息", true);
                    return;
                  }
                  void startReadingText(latest.content, `${latest.role_label} · 步骤${latest.step}`, `msg:${latest.index}`);
                }}
                onReadText={(txt, lbl, key) => void startReadingText(txt, lbl, key)}
                onStopPlayback={stopPlayback}
                activeItemKey={activeItemKey}
                isPlaying={isPlaying}
                isLoading={isLoading}
                localQueue={queue}
                localChunkIndex={chunkIndex}
                playbackToken={playbackTokenRef.current}
                chunkDuration={metrics.curChunkDur}
                audioRef={audioRef}
                externalPlayback={externalPlayback}
                currentCid={currentCid}
                onRegisterScrollBack={registerScrollBack}
                hasScrollBack={hasScrollBack}
                onTriggerScrollBack={() => scrollBackFnRef.current?.()}
              />
            </Tabs.Content>

            <Tabs.Content value="doc" className="outline-none">
              <DocTab
                pathInput={pathInput}
                onPathInputChange={setPathInput}
                onOpenPath={() => {
                  const val = pathInput.trim();
                  if (!val) return;
                  if (/\.[a-zA-Z0-9]{1,8}$/.test(val)) {
                    void openDocFile(val).catch(() => void browseDir(val));
                  } else {
                    void browseDir(val);
                  }
                }}
                quickRoots={quickRoots}
                currentDir={currentDir}
                parentDir={parentDir}
                dirItems={dirItems}
                onBrowseDir={(d) => void browseDir(d)}
                currentDoc={currentDoc}
                onOpenDoc={(p) => void openDocFile(p)}
                onCloseDoc={() => void browseDir(currentDir)}
                onReadText={(txt, lbl, key) => void startReadingText(txt, lbl, key)}
                onStopPlayback={stopPlayback}
                activeItemKey={activeItemKey}
                isPlaying={isPlaying}
                isLoading={isLoading}
                localQueue={queue}
                localChunkIndex={chunkIndex}
                playbackToken={playbackTokenRef.current}
                chunkDuration={metrics.curChunkDur}
                audioRef={audioRef}
                externalPlayback={externalPlayback}
                isDocTabActive={activeTab === "doc"}
                onRegisterScrollBack={registerScrollBack}
                hasScrollBack={hasScrollBack}
                onTriggerScrollBack={() => scrollBackFnRef.current?.()}
              />
            </Tabs.Content>

            <Tabs.Content value="custom" className="outline-none">
              <CustomTab
                text={customText}
                onChangeText={setCustomText}
                onRead={(txt) => void startReadingText(txt, "自由文本", "custom")}
              />
            </Tabs.Content>

            <Tabs.Content value="settings" className="outline-none">
              {config && (
                <SettingsTab
                  config={config}
                  catalog={catalog}
                  providerDefaults={providerDefaults}
                  failoverStatus={failoverStatus}
                  cacheStats={cacheStats}
                  onSaveConfig={saveConfigUpdate}
                  onTestProfile={async (profileId, overrideConfig) => {
                    try {
                      const res = await callTool<
                        SynthResult & { cache: { files: number; bytes: number }; failover_status: FailoverStatus }
                      >("reader_test_connection", {
                        profile_id: profileId,
                        ...(overrideConfig ? { config: overrideConfig } : {}),
                      });
                      setConfigured(true);
                      configuredRef.current = true;
                      setCacheStats(res.cache);
                      setFailoverStatus(res.failover_status);
                      stopPlayback();
                      const blob = base64ToBlob(res.audio_base64, res.mime_type || "audio/mpeg");
                      objectUrlRef.current = URL.createObjectURL(blob);
                      chunkDurationsRef.current = [Number(res.duration_sec || 0)];
                      setQueue(["连接成功，这是一段试听语音。"]);
                      queueRef.current = ["连接成功，这是一段试听语音。"];
                      setSourceLabel(res.profile_name || "试听");
                      setActiveItemKey("test");
                      setChunkDuration(Number(res.duration_sec || 0));
                      setIsPlaying(true);
                      if (audioRef.current) {
                        audioRef.current.src = objectUrlRef.current;
                        await audioRef.current.play();
                      }
                      showToast(`「${res.profile_name}」测试成功（延迟 ${res.latency_ms ?? 0} ms）`);
                    } catch (err: any) {
                      showToast(err?.message || "连接测试失败", true);
                    }
                  }}
                  onResetFailover={resetFailover}
                  onClearAllAutoRead={async () => {
                    const res = await callTool<{ config: AppConfig }>("reader_toggle_conv_auto_read", {
                      conversation_id: "__all__",
                      enabled: false,
                    });
                    setConfig(res.config);
                    configRef.current = res.config;
                    showToast("已关闭全部对话的自动朗读。");
                  }}
                  onClearCache={async () => {
                    const res = await callTool<{ removed: number; cache: { files: number; bytes: number } }>(
                      "reader_clear_cache",
                    );
                    setCacheStats(res.cache);
                    showToast(`已清理 ${res.removed} 个缓存音频文件。`);
                  }}
                />
              )}
            </Tabs.Content>
          </main>
        </Tabs.Root>

        <ToastOverlay toast={toast} onDismiss={() => setToast(null)} />

        <PlayerDock
          hasQueue={queue.length > 0}
          isPlaying={isPlaying}
          isLoading={isLoading}
          isPausedAudio={isPausedAudio}
          globalPaused={globalPaused}
          chunkIndex={chunkIndex}
          chunkCount={queue.length}
          sourceLabel={sourceLabel}
          currentChunkText={queue[chunkIndex] || ""}
          totalElapsed={metrics.totalElapsed}
          totalDuration={metrics.totalDuration}
          allExact={metrics.allExact}
          volume={volume}
          muted={muted}
          speed={config?.speed ?? 1.0}
          externalPlayback={externalPlayback}
          onSeekPreview={(sec) => {
            isSeekingRef.current = true;
            setPreviewSeekSec(sec);
          }}
          onSeekCommit={(sec) => {
            isSeekingRef.current = false;
            setPreviewSeekSec(null);
            if (queue.length === 0) return;
            const offsets = metrics.chunkOffsets;
            let targetIdx = 0;
            for (let i = 0; i < queue.length; i++) {
              if (offsets[i] <= sec) targetIdx = i;
              else break;
            }
            const localOffset = Math.max(0, sec - (offsets[targetIdx] || 0));
            if (targetIdx === chunkIndex && audioRef.current) {
              const cap = metrics.curChunkDur;
              audioRef.current.currentTime = cap > 0 ? Math.min(localOffset, Math.max(0, cap - 0.1)) : localOffset;
              setAudioTick((t) => t + 1);
            } else {
              void playChunkAt(targetIdx, playbackTokenRef.current, localOffset);
            }
          }}
          onPrevChunk={() => {
            if (chunkIndex > 0) void playChunkAt(chunkIndex - 1, playbackTokenRef.current);
          }}
          onTogglePlayPause={() => {
            const aud = audioRef.current;
            if (!aud || queue.length === 0) return;
            if (aud.paused) void aud.play();
            else aud.pause();
          }}
          onNextChunk={() => {
            if (chunkIndex + 1 < queue.length) void playChunkAt(chunkIndex + 1, playbackTokenRef.current);
          }}
          onStop={stopPlayback}
          onVolumeChange={(v) => {
            isDraggingVolRef.current = true;
            const clamped = Math.max(0, Math.min(1, v));
            const nextMuted = clamped > 0 && muted ? false : muted;
            setVolume(clamped);
            if (nextMuted !== muted) setMuted(nextMuted);
            if (audioRef.current) {
              audioRef.current.volume = clamped;
              audioRef.current.muted = nextMuted;
            }
            scheduleVolumeSave(clamped, nextMuted);
          }}
          onVolumeCommit={(v) => {
            const clamped = Math.max(0, Math.min(1, v));
            const nextMuted = clamped > 0 && muted ? false : muted;
            scheduleVolumeSave(clamped, nextMuted);
          }}
          onToggleMute={() => {
            const nextMuted = !muted;
            setMuted(nextMuted);
            if (audioRef.current) audioRef.current.muted = nextMuted;
            scheduleVolumeSave(volume, nextMuted);
          }}
          onSpeedChange={async (spd) => {
            if (!config) return;
            const next = { ...config, speed: spd };
            setConfig(next);
            configRef.current = next;
            if (audioRef.current) audioRef.current.playbackRate = spd / (chunkSynthSpeed || 1.0);
            await callTool("reader_save_config", { config: { speed: spd } }).catch(() => {});
          }}
        />
      </div>
    </Tooltip.Provider>
  );
};
