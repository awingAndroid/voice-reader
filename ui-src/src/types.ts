export type TabId = "chat" | "doc" | "custom" | "settings";

export interface SessionItem {
  key: string;
  id: string;
  title: string;
  source: string;
  modified: string;
  step_count: number;
}

export interface ChatMessage {
  index: number;
  role: "assistant" | "user";
  role_label: string;
  content: string;
  preview: string;
  step: number | string;
  time: string;
  char_count: number;
  truncated?: boolean;
}

export interface DocParagraph {
  index: number;
  heading: string;
  text: string;
  char_count: number;
}

export interface DocData {
  path: string;
  name: string;
  size_bytes: number;
  char_count: number;
  truncated?: boolean;
  paragraphs: DocParagraph[];
}

export interface DirItem {
  name: string;
  path: string;
  kind: "dir" | "file";
  size_bytes?: number;
}

export interface ProviderMeta {
  id: string;
  name: string;
  short_name: string;
  hint: string;
  default_endpoint?: string;
  default_base_url?: string;
  resource_ids?: { id: string; label: string }[];
  base_url_presets?: { url: string; label: string; model: string; voice: string }[];
  endpoint_presets?: { url: string; label: string }[];
  models?: string[];
  voices?: { id: string; label: string }[];
}

export interface TTSProfile {
  id: string;
  name: string;
  provider_type: string;
  enabled: boolean;
  settings: Record<string, any>;
}

export interface FailoverStatus {
  active_fallback: boolean;
  primary_profile_id: string;
  primary_profile_name: string;
  current_effective_profile_id: string;
  current_effective_profile_name: string;
  cooldowns: Record<
    string,
    {
      profile_name: string;
      reason: string;
      kind: string;
      remaining_sec: number;
    }
  >;
}

export interface AppConfig {
  schema_version?: number;
  primary_profile_id: string;
  fallback_profile_ids: string[];
  profiles: TTSProfile[];
  speed: number;
  volume: number;
  muted: boolean;
  skip_code: boolean;
  strip_markdown: boolean;
  strip_thinking: boolean;
  chunk_size: number;
  last_doc_dir: string;
  auto_read: boolean;
  auto_read_conversation_ids: string[];
  background_auto_read: boolean;
  copy_auto_read: boolean;
  copy_read_strict_match: boolean;
  follow_active_conversation: boolean;
  floating_bar_autostart: boolean;
  default_role_filter: "all" | "assistant" | "user";
  hotkeys: {
    read_selection: string;
    toggle_pause: string;
    stop_all: string;
  };
  failover_cooldown_minutes: number;
  failover_on_any_error: boolean;
}

export interface SynthResult {
  audio_base64: string;
  mime_type: string;
  size_bytes: number;
  duration_sec?: number;
  cached: boolean;
  native_speed?: number;
  latency_ms?: number;
  provider: string;
  profile_id: string;
  profile_name: string;
  voice: string;
  is_fallback: boolean;
  failover_events: { profile_id: string; profile_name: string; kind: string; error: string }[];
  failover_status?: FailoverStatus;
}

export interface ExternalPlayback {
  active: boolean;
  conversation_id: string;
  source: string;
  chunk_text: string;
  chunk_index: number;
  chunk_count: number;
  updated_at: number;
}

export interface GlobalControl {
  volume: number;
  muted: boolean;
  paused: boolean;
  stop_epoch: number;
}

export interface ToastItem {
  id: number;
  text: string;
  isError?: boolean;
  actionLabel?: string;
  onAction?: () => void;
}
