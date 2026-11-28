import React, { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Check, Eye, EyeOff, Plus, RotateCcw, Save, Trash2, Volume2, X } from "lucide-react";
import type { AppConfig, FailoverStatus, ProviderMeta, TTSProfile } from "../types";
import { isProfileConfigured } from "../utils/textSync";
import { RadixSwitch } from "./ui";

interface SettingsTabProps {
  config: AppConfig;
  catalog: ProviderMeta[];
  providerDefaults: Record<string, Record<string, any>>;
  failoverStatus: FailoverStatus | null;
  cacheStats: { files: number; bytes: number };
  onSaveConfig: (patch: Partial<AppConfig>, toastMsg?: string) => Promise<void>;
  onTestProfile: (profileId: string, overrideConfig?: Partial<AppConfig>) => Promise<void>;
  onResetFailover: () => Promise<void>;
  onClearAllAutoRead: () => Promise<void>;
  onClearCache: () => Promise<void>;
}

const SecretInput: React.FC<{
  value: string;
  placeholder?: string;
  onChange: (val: string) => void;
}> = ({ value, placeholder, onChange }) => {
  const [show, setShow] = useState(false);
  return (
    <div className="flex items-center gap-1.5">
      <input
        type={show ? "text" : "password"}
        value={value || ""}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        className="min-w-0 flex-1 rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
      />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        title={show ? "隐藏" : "显示"}
        className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg-2)] p-1 text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] cursor-pointer shrink-0"
      >
        {show ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
      </button>
    </div>
  );
};

const VoiceSelector: React.FC<{
  settings: Record<string, any>;
  meta: ProviderMeta;
  onChange: (voice: string) => void;
}> = ({ settings, meta, onChange }) => {
  const voice = String(settings.voice ?? "");
  const voices = meta.voices || [];
  const matched = voices.some((v) => v.id === voice);

  if (voices.length === 0) {
    return (
      <div className="flex flex-col gap-1">
        <label className="text-[11.5px] font-semibold">音色 ID / Voice</label>
        <input
          type="text"
          value={voice}
          onChange={(e) => onChange(e.target.value)}
          className="rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-1">
      <label className="text-[11.5px] font-semibold">音色 ID / Voice</label>
      <select
        value={matched ? voice : "__custom__"}
        onChange={(e) => {
          if (e.target.value !== "__custom__") onChange(e.target.value);
        }}
        className="rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
      >
        {voices.map((v) => (
          <option key={v.id} value={v.id}>
            {v.label}
          </option>
        ))}
        <option value="__custom__">自定义输入（如声音复刻 ID 或控制台音色）</option>
      </select>
      <input
        type="text"
        value={voice}
        placeholder="可填写任意控制台音色 ID 或复刻 ID (S_...)"
        onChange={(e) => onChange(e.target.value)}
        className="rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
      />
    </div>
  );
};

export const SettingsTab: React.FC<SettingsTabProps> = ({
  config,
  catalog,
  providerDefaults,
  failoverStatus,
  cacheStats,
  onSaveConfig,
  onTestProfile,
  onResetFailover,
  onClearAllAutoRead,
  onClearCache,
}) => {
  const [draftProfile, setDraftProfile] = useState<TTSProfile | null>(null);
  const [draftIsNew, setDraftIsNew] = useState(false);
  const [testingId, setTestingId] = useState<string>("");

  const [floatingBarAuto, setFloatingBarAuto] = useState(config.floating_bar_autostart);
  const [hkRead, setHkRead] = useState(config.hotkeys?.read_selection || "Alt+Right");
  const [hkPause, setHkPause] = useState(config.hotkeys?.toggle_pause || "Alt+Left");
  const [hkStop, setHkStop] = useState(config.hotkeys?.stop_all || "Alt+Down");
  const [stripThinking, setStripThinking] = useState(config.strip_thinking);
  const [copyAutoRead, setCopyAutoRead] = useState(config.copy_auto_read);
  const [copyStrict, setCopyStrict] = useState(config.copy_read_strict_match);
  const [bgAutoRead, setBgAutoRead] = useState(config.background_auto_read);
  const [failoverAny, setFailoverAny] = useState(config.failover_on_any_error);
  const [skipCode, setSkipCode] = useState(config.skip_code);
  const [stripMd, setStripMd] = useState(config.strip_markdown);
  const [cooldownMins, setCooldownMins] = useState(config.failover_cooldown_minutes || 10);
  const [chunkSize, setChunkSize] = useState(config.chunk_size || 140);

  useEffect(() => {
    setFloatingBarAuto(config.floating_bar_autostart);
    setHkRead(config.hotkeys?.read_selection || "Alt+Right");
    setHkPause(config.hotkeys?.toggle_pause || "Alt+Left");
    setHkStop(config.hotkeys?.stop_all || "Alt+Down");
    setStripThinking(config.strip_thinking);
    setCopyAutoRead(config.copy_auto_read);
    setCopyStrict(config.copy_read_strict_match);
    setBgAutoRead(config.background_auto_read);
    setFailoverAny(config.failover_on_any_error);
    setSkipCode(config.skip_code);
    setStripMd(config.strip_markdown);
    setCooldownMins(config.failover_cooldown_minutes || 10);
    setChunkSize(config.chunk_size || 140);
  }, [config]);

  const orderedChain = React.useMemo(() => {
    const byId = new Map(config.profiles.map((p) => [p.id, p]));
    const list: { profile: TTSProfile; role: "primary" | "backup" | "other"; backupIdx: number }[] = [];
    const primary = byId.get(config.primary_profile_id) || config.profiles[0];
    if (primary) list.push({ profile: primary, role: "primary", backupIdx: -1 });
    config.fallback_profile_ids.forEach((fid, idx) => {
      const p = byId.get(fid);
      if (p && p.id !== primary?.id) list.push({ profile: p, role: "backup", backupIdx: idx });
    });
    for (const p of config.profiles) {
      if (!list.some((x) => x.profile.id === p.id)) {
        list.push({ profile: p, role: "other", backupIdx: -1 });
      }
    }
    return list;
  }, [config]);

  const cooldowns = failoverStatus?.cooldowns || {};

  const openAddBackup = () => {
    const ptype = "deepseek_tts";
    const meta = catalog.find((m) => m.id === ptype);
    setDraftProfile({
      id: `backup-${Date.now().toString(36)}`,
      name: `副 API · ${meta?.short_name || ptype}`,
      provider_type: ptype,
      enabled: true,
      settings: JSON.parse(JSON.stringify(providerDefaults[ptype] || {})),
    });
    setDraftIsNew(true);
  };

  const openEditProfile = (p: TTSProfile) => {
    setDraftProfile(JSON.parse(JSON.stringify(p)));
    setDraftIsNew(false);
  };

  const commitDraft = (): { profiles: TTSProfile[]; fallback_profile_ids: string[]; draftId: string } | null => {
    if (!draftProfile) return null;
    const clean = { ...draftProfile, name: draftProfile.name.trim() || draftProfile.name };
    let nextProfiles: TTSProfile[];
    const nextFallbacks = [...config.fallback_profile_ids];
    if (draftIsNew) {
      nextProfiles = [...config.profiles, clean];
      if (!nextFallbacks.includes(clean.id)) nextFallbacks.push(clean.id);
    } else {
      nextProfiles = config.profiles.map((x) => (x.id === clean.id ? clean : x));
    }
    return { profiles: nextProfiles, fallback_profile_ids: nextFallbacks, draftId: clean.id };
  };

  const updateDraftSetting = (k: string, v: any) => {
    setDraftProfile((prev) => (prev ? { ...prev, settings: { ...prev.settings, [k]: v } } : prev));
  };

  const runTest = async (profileId: string, overrideConfig?: Partial<AppConfig>) => {
    setTestingId(profileId);
    try {
      await onTestProfile(profileId, overrideConfig);
    } finally {
      setTestingId("");
    }
  };

  const editorMeta = draftProfile ? catalog.find((m) => m.id === draftProfile.provider_type) : undefined;
  const hkReadOpts = ["Alt+Right", "Alt+Up", "Alt+R", "Ctrl+Shift+R", "F8"];
  const hkPauseOpts = ["Alt+Left", "Alt+P", "Ctrl+Shift+P", "F9"];
  const hkStopOpts = ["Alt+Down", "Alt+S", "Ctrl+Shift+S", "F10"];

  const inputCls =
    "w-full rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-1 text-[12px] text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]";

  return (
    <div className="flex flex-col gap-3 pb-4">
      <div className="flex items-center justify-between gap-2">
        <strong className="text-[12.5px]">主 API 与副 API 续力链</strong>
        <button
          type="button"
          onClick={openAddBackup}
          className="inline-flex items-center gap-1 rounded-md bg-[var(--vr-accent)] px-2.5 py-1 text-[11px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
        >
          <Plus className="w-3 h-3" /> 添加副 API
        </button>
      </div>
      <p className="text-[11px] text-[var(--vr-fg-2)] -mt-1.5">
        主 API 额度耗尽、限流或异常时，自动按顺序切换至下方已启用的副 API 接力朗读。
      </p>

      <div className="flex flex-col gap-2">
        {orderedChain.map(({ profile: p, role, backupIdx }) => {
          const meta = catalog.find((m) => m.id === p.provider_type);
          const hasKey = isProfileConfigured(p);
          const cd = cooldowns[p.id];
          return (
            <div
              key={p.id}
              className={`flex flex-col gap-1.5 rounded-lg border p-2.5 bg-[var(--vr-bg-2)] ${
                role === "primary" ? "border-[var(--vr-accent)]" : "border-[var(--vr-border)]"
              } ${!p.enabled ? "opacity-60" : ""}`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0 font-semibold text-[12px]">
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold shrink-0 ${
                      role === "primary"
                        ? "bg-[var(--vr-accent)] text-[var(--vr-accent-fg)]"
                        : "bg-[var(--vr-info-bg)] text-[var(--vr-accent)]"
                    }`}
                  >
                    {role === "primary" ? "主 API" : `副 #${backupIdx + 1}`}
                  </span>
                  <span className="truncate">{p.name}</span>
                </div>
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold shrink-0 ${
                    cd
                      ? "bg-[var(--vr-warn-bg)] text-[var(--vr-warn-fg)]"
                      : !p.enabled
                        ? "bg-[var(--vr-bg-3)] text-[var(--vr-fg-2)]"
                        : hasKey
                          ? "bg-[var(--vr-success-bg)] text-[var(--vr-success-fg)]"
                          : "bg-[var(--vr-warn-bg)] text-[var(--vr-warn-fg)]"
                  }`}
                >
                  {cd ? `冷却 ${cd.remaining_sec}s` : !p.enabled ? "已停用" : hasKey ? "已配密钥" : "未配密钥"}
                </span>
              </div>

              <div className="truncate text-[11px] text-[var(--vr-fg-2)]">
                {meta?.short_name || p.provider_type} · 音色：{p.settings?.voice || "默认"}
              </div>

              <div className="flex flex-wrap items-center gap-1">
                <button
                  type="button"
                  onClick={() => openEditProfile(p)}
                  className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
                >
                  编辑
                </button>
                <button
                  type="button"
                  disabled={testingId === p.id}
                  onClick={() => void runTest(p.id)}
                  className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] disabled:opacity-50 cursor-pointer"
                >
                  {testingId === p.id ? "试听中..." : "试听"}
                </button>
                {role !== "primary" && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        const oldPrimary = config.primary_profile_id;
                        const nextFallbacks = [
                          oldPrimary,
                          ...config.fallback_profile_ids.filter((id) => id !== p.id && id !== oldPrimary),
                        ];
                        void onSaveConfig(
                          { primary_profile_id: p.id, fallback_profile_ids: nextFallbacks },
                          `已将「${p.name}」设为主 API。`,
                        );
                      }}
                      className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
                    >
                      设为主 API
                    </button>
                    {backupIdx > 0 && (
                      <button
                        type="button"
                        title="上移优先级"
                        onClick={() => {
                          const arr = [...config.fallback_profile_ids];
                          [arr[backupIdx - 1], arr[backupIdx]] = [arr[backupIdx], arr[backupIdx - 1]];
                          void onSaveConfig({ fallback_profile_ids: arr });
                        }}
                        className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] p-1 hover:bg-[var(--vr-bg-3)] cursor-pointer"
                      >
                        <ArrowUp className="w-3 h-3" />
                      </button>
                    )}
                    {backupIdx >= 0 && backupIdx < config.fallback_profile_ids.length - 1 && (
                      <button
                        type="button"
                        title="下移优先级"
                        onClick={() => {
                          const arr = [...config.fallback_profile_ids];
                          [arr[backupIdx], arr[backupIdx + 1]] = [arr[backupIdx + 1], arr[backupIdx]];
                          void onSaveConfig({ fallback_profile_ids: arr });
                        }}
                        className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] p-1 hover:bg-[var(--vr-bg-3)] cursor-pointer"
                      >
                        <ArrowDown className="w-3 h-3" />
                      </button>
                    )}
                  </>
                )}
                <button
                  type="button"
                  onClick={() => {
                    const nextProfiles = config.profiles.map((x) =>
                      x.id === p.id ? { ...x, enabled: !x.enabled } : x,
                    );
                    void onSaveConfig({ profiles: nextProfiles });
                  }}
                  className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
                >
                  {p.enabled ? "停用" : "启用"}
                </button>
                {config.profiles.length > 1 && (
                  <button
                    type="button"
                    onClick={() => {
                      const nextProfiles = config.profiles.filter((x) => x.id !== p.id);
                      let nextPrimary = config.primary_profile_id;
                      let nextFallbacks = config.fallback_profile_ids.filter((id) => id !== p.id);
                      if (nextPrimary === p.id) {
                        nextPrimary = nextFallbacks[0] || nextProfiles[0].id;
                        nextFallbacks = nextFallbacks.filter((id) => id !== nextPrimary);
                      }
                      if (draftProfile?.id === p.id) setDraftProfile(null);
                      void onSaveConfig(
                        {
                          profiles: nextProfiles,
                          primary_profile_id: nextPrimary,
                          fallback_profile_ids: nextFallbacks,
                        },
                        `已删除「${p.name}」。`,
                      );
                    }}
                    className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2 py-0.5 text-[11px] text-[var(--vr-danger-fg)] hover:bg-[var(--vr-danger-bg)] cursor-pointer"
                  >
                    删除
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {draftProfile && editorMeta && (
        <div className="flex flex-col gap-2.5 rounded-lg border border-[var(--vr-accent)] bg-[var(--vr-bg-2)] p-3">
          <div className="flex items-center justify-between">
            <strong className="text-[12.5px]">
              {draftIsNew ? "添加副 API" : `编辑：${draftProfile.name}`}
            </strong>
            <button
              type="button"
              onClick={() => setDraftProfile(null)}
              className="rounded p-0.5 text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11.5px] font-semibold">配置名称</label>
            <input
              type="text"
              value={draftProfile.name}
              onChange={(e) => setDraftProfile({ ...draftProfile, name: e.target.value })}
              className={inputCls}
            />
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11.5px] font-semibold">TTS 引擎 / 协议</label>
            <select
              value={draftProfile.provider_type}
              onChange={(e) => {
                const nextType = e.target.value;
                const prevMeta = catalog.find((m) => m.id === draftProfile.provider_type);
                const nextMeta = catalog.find((m) => m.id === nextType);
                let nextName = draftProfile.name;
                if (draftIsNew || (prevMeta && draftProfile.name.includes(prevMeta.short_name))) {
                  const prefix = draftIsNew ? "副 API" : draftProfile.name.split("·")[0].trim() || "API";
                  nextName = `${prefix} · ${nextMeta?.short_name || nextType}`;
                }
                setDraftProfile({
                  ...draftProfile,
                  provider_type: nextType,
                  name: nextName,
                  settings: JSON.parse(JSON.stringify(providerDefaults[nextType] || {})),
                });
              }}
              className={inputCls}
            >
              {catalog.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
            <p className="text-[11px] text-[var(--vr-fg-2)]">{editorMeta.hint}</p>
          </div>

          {draftProfile.provider_type === "deepseek_tts" && (
            <>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">DeepSeek API Key</label>
                <SecretInput
                  value={draftProfile.settings.api_key}
                  placeholder="sk-..."
                  onChange={(v) => updateDraftSetting("api_key", v)}
                />
              </div>
              <VoiceSelector
                settings={draftProfile.settings}
                meta={editorMeta}
                onChange={(v) => updateDraftSetting("voice", v)}
              />
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">接口地址 (Endpoint)</label>
                <input
                  type="text"
                  value={draftProfile.settings.endpoint || ""}
                  onChange={(e) => updateDraftSetting("endpoint", e.target.value)}
                  className={inputCls}
                />
              </div>
            </>
          )}

          {draftProfile.provider_type === "doubao_v3" && (
            <>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">鉴权模式</label>
                <select
                  value={draftProfile.settings.auth_mode || "api_key"}
                  onChange={(e) => updateDraftSetting("auth_mode", e.target.value)}
                  className={inputCls}
                >
                  <option value="api_key">单个 API Key（X-Api-Key）</option>
                  <option value="app_token">AppID + Access Token（X-Api-App-Key）</option>
                </select>
              </div>
              {(draftProfile.settings.auth_mode || "api_key") === "app_token" ? (
                <>
                  <div className="flex flex-col gap-1">
                    <label className="text-[11.5px] font-semibold">AppID (X-Api-App-Key)</label>
                    <input
                      type="text"
                      value={draftProfile.settings.app_id || ""}
                      onChange={(e) => updateDraftSetting("app_id", e.target.value)}
                      className={inputCls}
                    />
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-[11.5px] font-semibold">Access Token (X-Api-Access-Key)</label>
                    <SecretInput
                      value={draftProfile.settings.access_token}
                      onChange={(v) => updateDraftSetting("access_token", v)}
                    />
                  </div>
                </>
              ) : (
                <div className="flex flex-col gap-1">
                  <label className="text-[11.5px] font-semibold">豆包语音 API Key (X-Api-Key)</label>
                  <SecretInput
                    value={draftProfile.settings.api_key}
                    placeholder="来自火山引擎语音技术控制台的 API Key"
                    onChange={(v) => updateDraftSetting("api_key", v)}
                  />
                </div>
              )}
              {editorMeta.resource_ids && (
                <div className="flex flex-col gap-1">
                  <label className="text-[11.5px] font-semibold">Resource ID (X-Api-Resource-Id)</label>
                  <select
                    value={
                      editorMeta.resource_ids.some((r) => r.id === draftProfile.settings.resource_id)
                        ? draftProfile.settings.resource_id
                        : "__custom__"
                    }
                    onChange={(e) => {
                      if (e.target.value !== "__custom__") updateDraftSetting("resource_id", e.target.value);
                    }}
                    className={inputCls}
                  >
                    {editorMeta.resource_ids.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.label}
                      </option>
                    ))}
                    <option value="__custom__">自定义 Resource ID</option>
                  </select>
                  <input
                    type="text"
                    value={draftProfile.settings.resource_id || ""}
                    onChange={(e) => updateDraftSetting("resource_id", e.target.value)}
                    className={inputCls}
                  />
                </div>
              )}
              <VoiceSelector
                settings={draftProfile.settings}
                meta={editorMeta}
                onChange={(v) => updateDraftSetting("voice", v)}
              />
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">接口地址 (Endpoint)</label>
                <input
                  type="text"
                  value={draftProfile.settings.endpoint || ""}
                  onChange={(e) => updateDraftSetting("endpoint", e.target.value)}
                  className={inputCls}
                />
              </div>
            </>
          )}

          {draftProfile.provider_type === "doubao_v1" && (
            <>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">AppID</label>
                <input
                  type="text"
                  value={draftProfile.settings.app_id || ""}
                  onChange={(e) => updateDraftSetting("app_id", e.target.value)}
                  className={inputCls}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Access Token</label>
                <SecretInput
                  value={draftProfile.settings.access_token}
                  onChange={(v) => updateDraftSetting("access_token", v)}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Cluster</label>
                <input
                  type="text"
                  value={draftProfile.settings.cluster || ""}
                  onChange={(e) => updateDraftSetting("cluster", e.target.value)}
                  className={inputCls}
                />
              </div>
              <VoiceSelector
                settings={draftProfile.settings}
                meta={editorMeta}
                onChange={(v) => updateDraftSetting("voice", v)}
              />
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Endpoint</label>
                <input
                  type="text"
                  value={draftProfile.settings.endpoint || ""}
                  onChange={(e) => updateDraftSetting("endpoint", e.target.value)}
                  className={inputCls}
                />
              </div>
            </>
          )}

          {draftProfile.provider_type === "openai_compat" && (
            <>
              {editorMeta.base_url_presets && (
                <div className="flex flex-col gap-1">
                  <label className="text-[11.5px] font-semibold">快捷服务预设</label>
                  <select
                    value=""
                    onChange={(e) => {
                      const hit = editorMeta.base_url_presets?.find((b) => b.url === e.target.value);
                      if (hit) {
                        setDraftProfile((prev) =>
                          prev
                            ? {
                                ...prev,
                                settings: {
                                  ...prev.settings,
                                  base_url: hit.url,
                                  model: hit.model,
                                  voice: hit.voice,
                                },
                              }
                            : prev,
                        );
                      }
                    }}
                    className={inputCls}
                  >
                    <option value="">选择常用服务商预设（可选）</option>
                    {editorMeta.base_url_presets.map((b) => (
                      <option key={b.url} value={b.url}>
                        {b.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Base URL</label>
                <input
                  type="text"
                  value={draftProfile.settings.base_url || ""}
                  onChange={(e) => updateDraftSetting("base_url", e.target.value)}
                  className={inputCls}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">API Key（本地服务可留空）</label>
                <SecretInput
                  value={draftProfile.settings.api_key}
                  onChange={(v) => updateDraftSetting("api_key", v)}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Model 模型名</label>
                <input
                  type="text"
                  value={draftProfile.settings.model || ""}
                  onChange={(e) => updateDraftSetting("model", e.target.value)}
                  className={inputCls}
                />
              </div>
              <VoiceSelector
                settings={draftProfile.settings}
                meta={editorMeta}
                onChange={(v) => updateDraftSetting("voice", v)}
              />
            </>
          )}

          {(draftProfile.provider_type === "minimax" ||
            draftProfile.provider_type === "fish_audio" ||
            draftProfile.provider_type === "elevenlabs" ||
            draftProfile.provider_type === "gemini_tts") && (
            <>
              {editorMeta.endpoint_presets && (
                <div className="flex flex-col gap-1">
                  <label className="text-[11.5px] font-semibold">接入区节点</label>
                  <select
                    value={draftProfile.settings.endpoint || editorMeta.endpoint_presets[0].url}
                    onChange={(e) => updateDraftSetting("endpoint", e.target.value)}
                    className={inputCls}
                  >
                    {editorMeta.endpoint_presets.map((ep) => (
                      <option key={ep.url} value={ep.url}>
                        {ep.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">API Key</label>
                <SecretInput
                  value={draftProfile.settings.api_key}
                  onChange={(v) => updateDraftSetting("api_key", v)}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">Model 模型名</label>
                <input
                  type="text"
                  value={draftProfile.settings.model || ""}
                  onChange={(e) => updateDraftSetting("model", e.target.value)}
                  className={inputCls}
                />
              </div>
              <VoiceSelector
                settings={draftProfile.settings}
                meta={editorMeta}
                onChange={(v) => updateDraftSetting("voice", v)}
              />
              <div className="flex flex-col gap-1">
                <label className="text-[11.5px] font-semibold">
                  {draftProfile.provider_type === "elevenlabs" || draftProfile.provider_type === "gemini_tts"
                    ? "Base URL"
                    : "Endpoint URL"}
                </label>
                <input
                  type="text"
                  value={
                    draftProfile.provider_type === "elevenlabs" || draftProfile.provider_type === "gemini_tts"
                      ? draftProfile.settings.base_url || ""
                      : draftProfile.settings.endpoint || ""
                  }
                  onChange={(e) =>
                    updateDraftSetting(
                      draftProfile.provider_type === "elevenlabs" || draftProfile.provider_type === "gemini_tts"
                        ? "base_url"
                        : "endpoint",
                      e.target.value,
                    )
                  }
                  className={inputCls}
                />
              </div>
            </>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={testingId === draftProfile.id}
              onClick={() => {
                const committed = commitDraft();
                if (!committed) return;
                setDraftIsNew(false);
                void runTest(committed.draftId, {
                  profiles: committed.profiles,
                  fallback_profile_ids: committed.fallback_profile_ids,
                });
              }}
              className="inline-flex items-center gap-1 rounded border border-[var(--vr-border)] bg-[var(--vr-bg)] px-2.5 py-1 text-[11.5px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
            >
              <Volume2 className="w-3.5 h-3.5" /> 试听此 API
            </button>
            <button
              type="button"
              onClick={async () => {
                const committed = commitDraft();
                if (!committed) return;
                const wasNew = draftIsNew;
                setDraftProfile(null);
                await onSaveConfig(
                  { profiles: committed.profiles, fallback_profile_ids: committed.fallback_profile_ids },
                  wasNew ? "已添加副 API 并保存。" : "已保存 API 配置。",
                );
              }}
              className="inline-flex items-center gap-1 rounded bg-[var(--vr-accent)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
            >
              <Check className="w-3.5 h-3.5" /> 完成并保存
            </button>
          </div>
        </div>
      )}

      <div className="h-px bg-[var(--vr-border)]" />
      <strong className="text-[12.5px]">悬浮栏与全局快捷键</strong>
      <p className="text-[11px] text-[var(--vr-fg-2)] -mt-1.5">
        左 Alt 与右 Alt 均可触发；按划选快捷键仅瞬时读取选区并还原剪贴板，不干扰语音输入。
      </p>

      <label className="flex items-center justify-between gap-2 text-[12px] cursor-pointer">
        <span>启动 AGY 时自动后台挂起桌面悬浮栏（可收起圆球）</span>
        <RadixSwitch checked={floatingBarAuto} onCheckedChange={setFloatingBarAuto} />
      </label>

      <div className="grid grid-cols-3 gap-1.5">
        <div className="flex flex-col gap-1">
          <label className="text-[11px] font-semibold">划选朗读</label>
          <select value={hkRead} onChange={(e) => setHkRead(e.target.value)} className={inputCls}>
            {(hkReadOpts.includes(hkRead) ? hkReadOpts : [hkRead, ...hkReadOpts]).map((v) => (
              <option key={v} value={v}>
                {v === "Alt+Right" ? "Alt + →" : v === "Alt+Up" ? "Alt + ↑" : v}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] font-semibold">全局暂停</label>
          <select value={hkPause} onChange={(e) => setHkPause(e.target.value)} className={inputCls}>
            {(hkPauseOpts.includes(hkPause) ? hkPauseOpts : [hkPause, ...hkPauseOpts]).map((v) => (
              <option key={v} value={v}>
                {v === "Alt+Left" ? "Alt + ←" : v}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] font-semibold">全部停止</label>
          <select value={hkStop} onChange={(e) => setHkStop(e.target.value)} className={inputCls}>
            {(hkStopOpts.includes(hkStop) ? hkStopOpts : [hkStop, ...hkStopOpts]).map((v) => (
              <option key={v} value={v}>
                {v === "Alt+Down" ? "Alt + ↓" : v}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="h-px bg-[var(--vr-border)]" />
      <strong className="text-[12.5px]">自动朗读与清洗策略</strong>

      <div className="flex flex-col gap-2">
        {(
          [
            ["过滤模型思考过程（<think> / 思考块 / 中间工具步）", stripThinking, setStripThinking],
            ["启用旧版「复制即读」（默认关闭，避免冲突）", copyAutoRead, setCopyAutoRead],
            ["旧版复制即读仅匹配整条 AI 回复全文", copyStrict, setCopyStrict],
            ["侧边栏与悬浮栏都关闭时也后台自动出声", bgAutoRead, setBgAutoRead],
            ["网络/超时/服务异常时自动切副 API 续力", failoverAny, setFailoverAny],
            ["跳过 Markdown 代码块（```...```）", skipCode, setSkipCode],
            ["清洗链接与 Markdown 符号", stripMd, setStripMd],
          ] as const
        ).map(([lbl, checked, setter]) => (
          <label key={lbl} className="flex items-center justify-between gap-2 text-[12px] text-[var(--vr-fg-2)] cursor-pointer">
            <span>{lbl}</span>
            <RadixSwitch checked={checked} onCheckedChange={setter} />
          </label>
        ))}
      </div>

      <div className="flex items-center justify-between border-t border-[var(--vr-border)] pt-2">
        <span className="text-[11px] text-[var(--vr-fg-2)]">
          已开启自动朗读的对话：{config.auto_read_conversation_ids.length} 个
        </span>
        <button
          type="button"
          disabled={config.auto_read_conversation_ids.length === 0}
          onClick={() => void onClearAllAutoRead()}
          className="rounded border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] disabled:opacity-45 cursor-pointer"
        >
          关闭全部自动朗读
        </button>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div className="flex flex-col gap-1">
          <label className="text-[11px] font-semibold">异常冷却跳过（分钟）</label>
          <input
            type="number"
            min={1}
            max={1440}
            value={cooldownMins}
            onChange={(e) => setCooldownMins(Number(e.target.value) || 10)}
            className={inputCls}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] font-semibold">分段字数（推荐 140 精准同步）</label>
          <input
            type="number"
            min={80}
            max={1000}
            step={20}
            value={chunkSize}
            onChange={(e) => setChunkSize(Number(e.target.value) || 140)}
            className={inputCls}
          />
        </div>
      </div>

      <div className="flex flex-wrap justify-end gap-2">
        <button
          type="button"
          onClick={() => void onResetFailover()}
          className="inline-flex items-center gap-1 rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2.5 py-1 text-[11.5px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
        >
          <RotateCcw className="w-3.5 h-3.5" /> 重置冷却状态
        </button>
        <button
          type="button"
          onClick={() =>
            void onSaveConfig(
              {
                floating_bar_autostart: floatingBarAuto,
                hotkeys: {
                  read_selection: hkRead,
                  toggle_pause: hkPause,
                  stop_all: hkStop,
                },
                strip_thinking: stripThinking,
                copy_auto_read: copyAutoRead,
                copy_read_strict_match: copyStrict,
                background_auto_read: bgAutoRead,
                failover_on_any_error: failoverAny,
                skip_code: skipCode,
                strip_markdown: stripMd,
                failover_cooldown_minutes: cooldownMins,
                chunk_size: chunkSize,
              },
              "全部设置已保存到本机（快捷键即时生效）。",
            )
          }
          className="inline-flex items-center gap-1 rounded-md bg-[var(--vr-accent)] px-3 py-1 text-[11.5px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
        >
          <Save className="w-3.5 h-3.5" /> 保存全部设置
        </button>
      </div>

      <div className="flex items-center justify-between border-t border-[var(--vr-border)] pt-2">
        <span className="text-[11px] text-[var(--vr-fg-2)]">
          本地缓存：{cacheStats.files} 个音频片段（{(cacheStats.bytes / (1024 * 1024)).toFixed(1)} MB）
        </span>
        <button
          type="button"
          onClick={() => void onClearCache()}
          className="inline-flex items-center gap-1 rounded border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2 py-0.5 text-[11px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
        >
          <Trash2 className="w-3 h-3" /> 清空缓存
        </button>
      </div>
    </div>
  );
};
