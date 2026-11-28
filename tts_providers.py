"""Multi-provider TTS adapters, profile failover chain, config persistence, and audio cache.

Pure Python standard library only.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

MAX_CACHE_FILES = 200
MAX_CACHE_BYTES = 200 * 1024 * 1024

PROVIDER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "deepseek_tts",
        "name": "DeepSeek 语音合成（官方 API · 首选）",
        "short_name": "DeepSeek TTS",
        "hint": "使用 DeepSeek 官方 API Key 调用 /v1/tools/tts，自动检测中/粤/英/日/韩等 10 种语种，默认返回 24kHz WAV 音频。",
        "default_endpoint": "https://api.deepseek.com/v1/tools/tts",
        "voices": [
            {"id": "stella", "label": "stella · 海星（女声 · 默认）"},
            {"id": "tide", "label": "tide · 暗潮（男声）"},
        ],
    },
    {
        "id": "doubao_v3",
        "name": "豆包语音 V3 大模型（火山引擎）",
        "short_name": "豆包语音 V3",
        "hint": "请使用火山引擎「豆包语音 / 语音技术」控制台的密钥（非火山方舟 Ark 对话 Key）。",
        "default_endpoint": "https://openspeech.bytedance.com/api/v3/tts/unidirectional",
        "resource_ids": [
            {"id": "seed-tts-2.0", "label": "seed-tts-2.0（豆包语音大模型 2.0）"},
            {"id": "seed-tts-1.0", "label": "seed-tts-1.0（豆包语音大模型 1.0）"},
            {"id": "volc.service_type.10029", "label": "volc.service_type.10029（传统大模型资源ID）"},
            {"id": "seed-icl-2.0", "label": "seed-icl-2.0（声音复刻 2.0）"},
        ],
        "voices": [
            {"id": "zh_female_xiaohe_uranus_bigtts", "label": "小何 2.0（自然女声 · 推荐）"},
            {"id": "zh_female_vv_uranus_bigtts", "label": "VV 2.0（亲切女声）"},
            {"id": "zh_male_m191_uranus_bigtts", "label": "云舟 2.0（沉稳男声）"},
            {"id": "zh_female_cancan_mars_bigtts", "label": "灿灿（通用活力女声 · 1.0）"},
            {"id": "zh_female_shuangkuaisisi_moon_bigtts", "label": "爽快思思（女声 · 1.0）"},
            {"id": "zh_male_yangguangqingnian_moon_bigtts", "label": "阳光青年（男声 · 1.0）"},
            {"id": "zh_male_wenrouxiaoge_mars_bigtts", "label": "温柔小哥（男声 · 1.0）"},
            {"id": "BV001_streaming", "label": "通用女声 BV001"},
            {"id": "BV002_streaming", "label": "通用男声 BV002"},
            {"id": "BV700_V2_streaming", "label": "灿灿 V2 BV700"},
        ],
    },
    {
        "id": "doubao_v1",
        "name": "豆包语音 V1 经典接口（AppID + Token）",
        "short_name": "豆包语音 V1",
        "hint": "适用于火山引擎语音技术旧版 AppID + Access Token + Cluster 鉴权。",
        "default_endpoint": "https://openspeech.bytedance.com/api/v1/tts",
        "voices": [
            {"id": "BV001_streaming", "label": "通用女声 BV001"},
            {"id": "BV002_streaming", "label": "通用男声 BV002"},
            {"id": "BV700_V2_streaming", "label": "灿灿 V2"},
            {"id": "BV406_streaming", "label": "梓梓 BV406"},
            {"id": "BV123_streaming", "label": "阳光青年 BV123"},
            {"id": "BV104_streaming", "label": "温柔淑女 BV104"},
        ],
    },
    {
        "id": "openai_compat",
        "name": "OpenAI 兼容协议（OpenAI / 硅基流动 / 阶跃 / 本地）",
        "short_name": "OpenAI 兼容",
        "hint": "任何兼容 /v1/audio/speech 协议的服务均可通过修改 Base URL 与 Model 直接接入。",
        "base_url_presets": [
            {"url": "https://api.openai.com/v1", "label": "OpenAI 官方", "model": "gpt-4o-mini-tts", "voice": "alloy"},
            {"url": "https://api.siliconflow.cn/v1", "label": "硅基流动 SiliconFlow", "model": "FunAudioLLM/CosyVoice2-0.5B", "voice": "FunAudioLLM/CosyVoice2-0.5B:alex"},
            {"url": "https://api.stepfun.com/v1", "label": "阶跃星辰 StepFun", "model": "step-tts-mini", "voice": "cixingnansheng"},
            {"url": "http://127.0.0.1:8880/v1", "label": "本地兼容服务 (Kokoro / FastAPI)", "model": "kokoro", "voice": "zf_xiaoxiao"},
        ],
        "voices": [
            {"id": "alloy", "label": "Alloy"},
            {"id": "nova", "label": "Nova"},
            {"id": "shimmer", "label": "Shimmer"},
            {"id": "echo", "label": "Echo"},
            {"id": "onyx", "label": "Onyx"},
            {"id": "sage", "label": "Sage"},
            {"id": "FunAudioLLM/CosyVoice2-0.5B:alex", "label": "CosyVoice2 Alex（硅基流动）"},
            {"id": "FunAudioLLM/CosyVoice2-0.5B:anna", "label": "CosyVoice2 Anna（硅基流动）"},
        ],
    },
    {
        "id": "minimax",
        "name": "MiniMax 语音大模型（T2A v2）",
        "short_name": "MiniMax",
        "hint": "支持 speech-02-hd / speech-02-turbo；国内账号选 minimaxi.com，海外选 minimax.io。",
        "endpoint_presets": [
            {"url": "https://api.minimaxi.com/v1/t2a_v2", "label": "国内版 api.minimaxi.com"},
            {"url": "https://api.minimax.io/v1/t2a_v2", "label": "海外版 api.minimax.io"},
        ],
        "models": ["speech-02-hd", "speech-02-turbo", "speech-01-hd"],
        "voices": [
            {"id": "male-qn-qingse", "label": "青涩青年音色"},
            {"id": "female-shaonv", "label": "少女音色"},
            {"id": "female-yujie", "label": "御姐音色"},
            {"id": "male-qn-jingying", "label": "精英青年音色"},
            {"id": "presenter_male", "label": "男性主持人"},
            {"id": "presenter_female", "label": "女性主持人"},
            {"id": "audiobook_male_1", "label": "男性有声书 1"},
            {"id": "audiobook_female_1", "label": "女性有声书 1"},
        ],
    },
    {
        "id": "fish_audio",
        "name": "Fish Audio（s2.1-pro / 自定义音色）",
        "short_name": "Fish Audio",
        "hint": "填写 Fish Audio API Key 与模型音色 Reference ID（可留空使用默认声音）。",
        "default_endpoint": "https://api.fish.audio/v1/tts",
        "models": ["s2.1-pro", "s2.1-pro-free", "s1"],
        "voices": [
            {"id": "", "label": "默认系统音色（不传 reference_id）"},
            {"id": "7f92f8afb8ec43bf81429cc1c9199cb1", "label": "示例 Reference ID（可替换）"},
        ],
    },
    {
        "id": "elevenlabs",
        "name": "ElevenLabs（多语言高表现力）",
        "short_name": "ElevenLabs",
        "hint": "使用 xi-api-key 鉴权，支持 eleven_multilingual_v2 与 eleven_flash_v2_5。",
        "default_base_url": "https://api.elevenlabs.io",
        "models": ["eleven_multilingual_v2", "eleven_flash_v2_5", "eleven_turbo_v2_5"],
        "voices": [
            {"id": "21m00Tcm4TlvDq8ikWAM", "label": "Rachel（通用女声）"},
            {"id": "pNInz6obpgDQGcFmaJgB", "label": "Adam（深沉男声）"},
            {"id": "EXAVITQu4vr4xnSDxMaL", "label": "Sarah（柔和女声）"},
            {"id": "JBFqnCBsd6RMkjVDRZzb", "label": "George（叙事男声）"},
        ],
    },
    {
        "id": "gemini_tts",
        "name": "Google Gemini TTS",
        "short_name": "Gemini TTS",
        "hint": "使用 Gemini API Key 调用原生音频模型（自动将 PCM 音频封装为 WAV 播放）。",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "models": ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"],
        "voices": [
            {"id": "Kore", "label": "Kore（自然平衡）"},
            {"id": "Puck", "label": "Puck（轻快清晰）"},
            {"id": "Charon", "label": "Charon（沉稳低音）"},
            {"id": "Fenrir", "label": "Fenrir（有力男声）"},
            {"id": "Aoede", "label": "Aoede（柔和女声）"},
            {"id": "Leda", "label": "Leda（明快女声）"},
            {"id": "Orus", "label": "Orus（厚重男声）"},
            {"id": "Zephyr", "label": "Zephyr（清澈平稳）"},
        ],
    },
]

PROVIDER_META_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVIDER_CATALOG}

PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "deepseek_tts": {
        "endpoint": "https://api.deepseek.com/v1/tools/tts",
        "api_key": "",
        "voice": "stella",
        "format": "wav",
        "filter_markdown": True,
    },
    "doubao_v3": {
        "endpoint": "https://openspeech.bytedance.com/api/v3/tts/unidirectional",
        "auth_mode": "api_key",
        "api_key": "",
        "app_id": "",
        "access_token": "",
        "resource_id": "seed-tts-2.0",
        "voice": "zh_female_xiaohe_uranus_bigtts",
    },
    "doubao_v1": {
        "endpoint": "https://openspeech.bytedance.com/api/v1/tts",
        "app_id": "",
        "access_token": "",
        "cluster": "volcano_tts",
        "voice": "BV001_streaming",
    },
    "openai_compat": {
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "gpt-4o-mini-tts",
        "voice": "alloy",
    },
    "minimax": {
        "endpoint": "https://api.minimaxi.com/v1/t2a_v2",
        "api_key": "",
        "model": "speech-02-hd",
        "voice": "female-shaonv",
    },
    "fish_audio": {
        "endpoint": "https://api.fish.audio/v1/tts",
        "api_key": "",
        "model": "s2.1-pro",
        "voice": "",
    },
    "elevenlabs": {
        "base_url": "https://api.elevenlabs.io",
        "api_key": "",
        "model": "eleven_multilingual_v2",
        "voice": "21m00Tcm4TlvDq8ikWAM",
    },
    "gemini_tts": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "api_key": "",
        "model": "gemini-2.5-flash-preview-tts",
        "voice": "Kore",
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 6,
    "primary_profile_id": "primary-doubao",
    "fallback_profile_ids": [],
    "profiles": [
        {
            "id": "primary-doubao",
            "name": "主 API · 豆包语音 V3",
            "provider_type": "doubao_v3",
            "enabled": True,
            "settings": copy.deepcopy(PROVIDER_DEFAULTS["doubao_v3"]),
        }
    ],
    "speed": 1.0,
    "volume": 1.0,
    "muted": False,
    "skip_code": True,
    "strip_markdown": True,
    "strip_thinking": True,
    "chunk_size": 140,
    "last_doc_dir": "",
    "auto_read": False,
    "auto_read_conversation_ids": [],
    "background_auto_read": False,
    "copy_auto_read": False,
    "copy_read_strict_match": True,
    "follow_active_conversation": True,
    "floating_bar_autostart": True,
    "default_role_filter": "assistant",
    "hotkeys": {
        "read_selection": "Alt+Right",
        "toggle_pause": "Alt+Left",
        "stop_all": "Alt+Down",
    },
    "failover_cooldown_minutes": 10,
    "failover_on_any_error": True,
}


def _deep_merge(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _settings_configured(provider_type: str, settings: dict[str, Any]) -> bool:
    if provider_type == "doubao_v3":
        if settings.get("auth_mode") == "app_token":
            return bool(str(settings.get("app_id", "")).strip() and str(settings.get("access_token", "")).strip())
        return bool(str(settings.get("api_key", "")).strip())
    if provider_type == "doubao_v1":
        return bool(str(settings.get("app_id", "")).strip() and str(settings.get("access_token", "")).strip())
    if provider_type == "openai_compat":
        base = str(settings.get("base_url", "")).strip()
        is_local = "127.0.0.1" in base or "localhost" in base
        return bool(base) and (is_local or bool(str(settings.get("api_key", "")).strip()))
    return bool(str(settings.get("api_key", "")).strip())


def is_profile_configured(profile: dict[str, Any]) -> bool:
    ptype = str(profile.get("provider_type", "doubao_v3"))
    settings = profile.get("settings") or {}
    return _settings_configured(ptype, settings)


def get_primary_profile(cfg: dict[str, Any]) -> dict[str, Any]:
    profiles = cfg.get("profiles") or []
    pid = cfg.get("primary_profile_id", "")
    for p in profiles:
        if p.get("id") == pid:
            return p
    return profiles[0]


def get_profile_by_id(cfg: dict[str, Any], profile_id: str) -> dict[str, Any] | None:
    for p in cfg.get("profiles") or []:
        if p.get("id") == profile_id:
            return p
    return None


def get_ordered_profiles(cfg: dict[str, Any], only_enabled_configured: bool = True) -> list[dict[str, Any]]:
    profiles = cfg.get("profiles") or []
    by_id = {p["id"]: p for p in profiles if p.get("id")}
    ordered_ids: list[str] = []
    primary_id = cfg.get("primary_profile_id", "")
    if primary_id in by_id:
        ordered_ids.append(primary_id)
    for fid in cfg.get("fallback_profile_ids") or []:
        if fid in by_id and fid not in ordered_ids:
            ordered_ids.append(fid)
    out: list[dict[str, Any]] = []
    for pid in ordered_ids:
        prof = by_id[pid]
        if only_enabled_configured:
            if not prof.get("enabled", True) or not is_profile_configured(prof):
                continue
        out.append(prof)
    return out


def is_any_profile_configured(cfg: dict[str, Any]) -> bool:
    return len(get_ordered_profiles(cfg, only_enabled_configured=True)) > 0


def _normalize_profile(raw: dict[str, Any], idx: int) -> dict[str, Any]:
    ptype = str(raw.get("provider_type") or "doubao_v3").strip()
    if ptype not in PROVIDER_DEFAULTS:
        ptype = "doubao_v3"
    pid = str(raw.get("id") or f"profile-{idx}-{uuid.uuid4().hex[:6]}").strip()
    short_name = PROVIDER_META_MAP.get(ptype, {}).get("short_name", ptype)
    name = str(raw.get("name") or short_name).strip() or short_name
    settings = _deep_merge(PROVIDER_DEFAULTS[ptype], dict(raw.get("settings") or {}))
    return {
        "id": pid,
        "name": name,
        "provider_type": ptype,
        "enabled": bool(raw.get("enabled", True)),
        "settings": settings,
    }


def _normalize_config(raw: dict[str, Any]) -> dict[str, Any]:
    incoming_ver = int(raw.get("schema_version") or 1)
    base = copy.deepcopy(DEFAULT_CONFIG)
    for key in (
        "speed",
        "volume",
        "muted",
        "skip_code",
        "strip_markdown",
        "strip_thinking",
        "chunk_size",
        "last_doc_dir",
        "auto_read",
        "auto_read_conversation_ids",
        "background_auto_read",
        "copy_auto_read",
        "copy_read_strict_match",
        "follow_active_conversation",
        "floating_bar_autostart",
        "default_role_filter",
        "hotkeys",
        "failover_cooldown_minutes",
        "failover_on_any_error",
    ):
        if key in raw:
            base[key] = raw[key]

    # Upgrade legacy configs losslessly without touching API keys or profiles
    if incoming_ver < 3:
        base["follow_active_conversation"] = False
    if incoming_ver < 4:
        base["background_auto_read"] = False
        base["copy_read_strict_match"] = True
    if incoming_ver < 5:
        base["copy_auto_read"] = False
        base["floating_bar_autostart"] = True
        base["follow_active_conversation"] = True
        base["default_role_filter"] = "assistant"
        base["hotkeys"] = copy.deepcopy(DEFAULT_CONFIG["hotkeys"])
    if incoming_ver < 6:
        if int(base.get("chunk_size", 350) or 350) == 350:
            base["chunk_size"] = 140

    base["auto_read"] = False
    base["schema_version"] = 6
    base["speed"] = max(0.5, min(2.5, float(base.get("speed", 1.0) or 1.0)))
    vol_raw = base.get("volume", 1.0)
    base["volume"] = max(0.0, min(1.0, float(1.0 if vol_raw is None else vol_raw)))
    base["muted"] = bool(base.get("muted", False))
    base["chunk_size"] = max(80, min(1000, int(base.get("chunk_size", 140) or 140)))
    base["failover_cooldown_minutes"] = max(1, min(1440, int(base.get("failover_cooldown_minutes", 10) or 10)))
    for bkey in (
        "skip_code",
        "strip_markdown",
        "strip_thinking",
        "auto_read",
        "background_auto_read",
        "copy_auto_read",
        "copy_read_strict_match",
        "follow_active_conversation",
        "floating_bar_autostart",
        "failover_on_any_error",
    ):
        base[bkey] = bool(base[bkey])
    base["last_doc_dir"] = str(base.get("last_doc_dir", "") or "")
    rf = str(base.get("default_role_filter") or "assistant").strip()
    base["default_role_filter"] = rf if rf in ("assistant", "all", "user") else "assistant"

    default_hotkeys = DEFAULT_CONFIG["hotkeys"]
    raw_hk = base.get("hotkeys")
    clean_hk: dict[str, str] = {}
    for hk_key, hk_def in default_hotkeys.items():
        val = str((raw_hk or {}).get(hk_key, "") if isinstance(raw_hk, dict) else "").strip()
        clean_hk[hk_key] = val or hk_def
    base["hotkeys"] = clean_hk

    conv_ids: list[str] = []
    for cid in base.get("auto_read_conversation_ids") or []:
        s = str(cid or "").strip()
        if s and s not in conv_ids:
            conv_ids.append(s)
    base["auto_read_conversation_ids"] = conv_ids[-50:]

    raw_profiles = raw.get("profiles")
    if isinstance(raw_profiles, list) and len(raw_profiles) > 0:
        profiles = [_normalize_profile(p, i) for i, p in enumerate(raw_profiles) if isinstance(p, dict)]
    else:
        profiles = []
    if not profiles:
        profiles = copy.deepcopy(DEFAULT_CONFIG["profiles"])

    seen_ids: set[str] = set()
    dedup_profiles: list[dict[str, Any]] = []
    for p in profiles:
        if p["id"] in seen_ids:
            p["id"] = f"{p['id']}-{uuid.uuid4().hex[:4]}"
        seen_ids.add(p["id"])
        dedup_profiles.append(p)
    base["profiles"] = dedup_profiles

    valid_ids = {p["id"] for p in dedup_profiles}
    primary_id = str(raw.get("primary_profile_id") or "")
    if primary_id not in valid_ids:
        primary_id = dedup_profiles[0]["id"]
    base["primary_profile_id"] = primary_id

    fallbacks: list[str] = []
    for fid in raw.get("fallback_profile_ids") or []:
        if isinstance(fid, str) and fid in valid_ids and fid != primary_id and fid not in fallbacks:
            fallbacks.append(fid)
    base["fallback_profile_ids"] = fallbacks
    return base


def _migrate_legacy_config(raw: dict[str, Any]) -> dict[str, Any]:
    providers = raw.get("providers")
    if not isinstance(providers, dict):
        return _normalize_config(raw)

    active_pid = str(raw.get("active_provider") or "doubao_v3")
    if active_pid not in PROVIDER_DEFAULTS:
        active_pid = "doubao_v3"

    profiles: list[dict[str, Any]] = []
    fallback_ids: list[str] = []

    primary_settings = _deep_merge(PROVIDER_DEFAULTS[active_pid], dict(providers.get(active_pid) or {}))
    primary_short = PROVIDER_META_MAP.get(active_pid, {}).get("short_name", active_pid)
    primary_id = f"primary-{active_pid}"
    profiles.append(
        {
            "id": primary_id,
            "name": f"主 API · {primary_short}",
            "provider_type": active_pid,
            "enabled": True,
            "settings": primary_settings,
        }
    )

    for pid, pdata in providers.items():
        if pid == active_pid or pid not in PROVIDER_DEFAULTS or not isinstance(pdata, dict):
            continue
        merged_settings = _deep_merge(PROVIDER_DEFAULTS[pid], pdata)
        if _settings_configured(pid, merged_settings):
            short = PROVIDER_META_MAP.get(pid, {}).get("short_name", pid)
            fid = f"backup-{pid}"
            profiles.append(
                {
                    "id": fid,
                    "name": f"副 API · {short}",
                    "provider_type": pid,
                    "enabled": True,
                    "settings": merged_settings,
                }
            )
            fallback_ids.append(fid)

    migrated = dict(raw)
    migrated.pop("providers", None)
    migrated.pop("active_provider", None)
    migrated["schema_version"] = 4
    migrated["primary_profile_id"] = primary_id
    migrated["fallback_profile_ids"] = fallback_ids
    migrated["profiles"] = profiles
    return _normalize_config(migrated)


class ConfigManager:
    """Thread-safe atomic JSON configuration stored in PLUGIN_DATA."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"

    def load(self) -> dict[str, Any]:
        if not self.config_path.is_file():
            return copy.deepcopy(DEFAULT_CONFIG)
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if "providers" in raw and not (isinstance(raw.get("profiles"), list) and len(raw.get("profiles", [])) > 0):
                    return _migrate_legacy_config(raw)
                return _normalize_config(raw)
        except (OSError, ValueError):
            pass
        return copy.deepcopy(DEFAULT_CONFIG)

    def save(self, update: dict[str, Any]) -> dict[str, Any]:
        current = self.load()
        merged = copy.deepcopy(current)
        for k, v in update.items():
            merged[k] = copy.deepcopy(v)
        normalized = _normalize_config(merged)
        tmp = self.config_path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.config_path)
        return normalized


def classify_error(err_msg: str) -> str:
    lower = err_msg.lower()
    quota_tokens = (
        "402",
        "429",
        "quota",
        "insufficient",
        "balance",
        "exceeded",
        "exhausted",
        "rate limit",
        "ratelimit",
        "too many requests",
        "resource_exhausted",
        "1008",
        "45000000",
        "欠费",
        "额度",
        "配额",
        "余额",
        "超限",
        "限流",
    )
    if any(tok in lower for tok in quota_tokens):
        return "quota"
    auth_tokens = ("401", "403", "invalid", "unauthorized", "permission", "forbidden", "鉴权")
    if any(tok in lower for tok in auth_tokens):
        return "auth"
    return "error"


class FailoverTracker:
    """Cross-process cooldown tracker for primary/fallback TTS profiles."""

    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "failover_state.json"
        self._lock = threading.Lock()

    def _load_unlocked(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except (OSError, ValueError):
            pass
        return {}

    def _save_unlocked(self, state: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def _prune_expired(self, state: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        now = time.time()
        return {k: v for k, v in state.items() if float(v.get("until", 0)) > now}

    def mark_failed(
        self,
        profile_id: str,
        profile_name: str,
        reason: str,
        kind: str,
        cooldown_seconds: int,
    ) -> None:
        with self._lock:
            state = self._prune_expired(self._load_unlocked())
            state[profile_id] = {
                "profile_name": profile_name,
                "reason": reason[:300],
                "kind": kind,
                "until": time.time() + max(10, cooldown_seconds),
            }
            self._save_unlocked(state)

    def clear_profile(self, profile_id: str) -> None:
        with self._lock:
            state = self._prune_expired(self._load_unlocked())
            if profile_id in state:
                del state[profile_id]
                self._save_unlocked(state)

    def clear(self) -> None:
        with self._lock:
            if self.path.is_file():
                try:
                    self.path.unlink()
                except OSError:
                    pass

    def get_cooldown(self, profile_id: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._prune_expired(self._load_unlocked())
            return state.get(profile_id)

    def get_status(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            state = self._prune_expired(self._load_unlocked())
        now = time.time()
        primary = get_primary_profile(cfg)
        ordered = get_ordered_profiles(cfg, only_enabled_configured=True)
        ready = [p for p in ordered if p["id"] not in state]
        effective = ready[0] if ready else (ordered[0] if ordered else primary)
        cooldowns = {
            pid: {
                "profile_name": info.get("profile_name", pid),
                "reason": info.get("reason", ""),
                "kind": info.get("kind", "error"),
                "until": float(info.get("until", 0)),
                "remaining_sec": max(1, int(float(info.get("until", 0)) - now)),
            }
            for pid, info in state.items()
        }
        active_fallback = bool(
            primary["id"] in cooldowns and effective["id"] != primary["id"]
        )
        return {
            "active_fallback": active_fallback,
            "primary_profile_id": primary["id"],
            "primary_profile_name": primary["name"],
            "current_effective_profile_id": effective["id"],
            "current_effective_profile_name": effective["name"],
            "cooldowns": cooldowns,
        }


class AudioCache:
    """Disk-backed audio chunk cache to avoid duplicate TTS billing."""

    def __init__(self, data_dir: Path):
        self.cache_dir = Path(data_dir) / "audio_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(provider_type: str, text: str, voice: str, speed: float, model_or_res: str) -> str:
        raw = json.dumps(
            [provider_type, text, voice, round(speed, 2), model_or_res],
            ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def get(self, key: str) -> tuple[bytes, str] | None:
        for ext, mime in ((".mp3", "audio/mpeg"), (".wav", "audio/wav"), (".ogg", "audio/ogg")):
            path = self.cache_dir / f"{key}{ext}"
            if path.is_file():
                try:
                    os.utime(path, None)
                    data = path.read_bytes()
                    if ext == ".wav":
                        fixed = fix_wav_header(data)
                        if fixed is not data:
                            try:
                                path.write_bytes(fixed)
                            except OSError:
                                pass
                        data = fixed
                    return data, mime
                except OSError:
                    return None
        return None

    def put(self, key: str, audio: bytes, mime_type: str) -> None:
        ext = ".wav" if "wav" in mime_type else (".ogg" if "ogg" in mime_type else ".mp3")
        if ext == ".wav":
            audio = fix_wav_header(audio)
        path = self.cache_dir / f"{key}{ext}"
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(audio)
        os.replace(tmp, path)
        self._prune()

    def _prune(self) -> None:
        files = [p for p in self.cache_dir.iterdir() if p.is_file() and not p.name.endswith(".tmp")]
        total_bytes = sum(p.stat().st_size for p in files)
        if len(files) <= MAX_CACHE_FILES and total_bytes <= MAX_CACHE_BYTES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        while files and (len(files) > MAX_CACHE_FILES or total_bytes > MAX_CACHE_BYTES):
            victim = files.pop(0)
            try:
                size = victim.stat().st_size
                victim.unlink()
                total_bytes -= size
            except OSError:
                break

    def stats(self) -> dict[str, Any]:
        files = [p for p in self.cache_dir.iterdir() if p.is_file() and not p.name.endswith(".tmp")]
        total_bytes = sum(p.stat().st_size for p in files)
        return {"files": len(files), "bytes": total_bytes}

    def clear(self) -> dict[str, Any]:
        removed = 0
        for p in self.cache_dir.iterdir():
            if p.is_file():
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        return {"removed": removed}


def _open_http(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int = 60,
):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **headers}
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    ctx = ssl.create_default_context()
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络连接失败：{exc.reason}") from exc


def wrap_pcm_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, bits: int = 16) -> bytes:
    byte_rate = sample_rate * channels * (bits // 8)
    block_align = channels * (bits // 8)
    data_size = len(pcm_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits,
        b"data",
        data_size,
    )
    return header + pcm_bytes


def fix_wav_header(audio_bytes: bytes) -> bytes:
    """Patch streaming WAV headers whose RIFF or data chunk size is 0xFFFFFFFF or mismatched."""
    if len(audio_bytes) < 44 or audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        return audio_bytes
    riff_size = struct.unpack_from("<I", audio_bytes, 4)[0]
    pos = 12
    data_size_pos = -1
    data_size_val = 0
    while pos + 8 <= len(audio_bytes):
        cid = audio_bytes[pos : pos + 4]
        csz = struct.unpack_from("<I", audio_bytes, pos + 4)[0]
        if cid == b"data":
            data_size_pos = pos + 4
            data_size_val = csz
            break
        step = 8 + csz + (csz & 1)
        if step <= 8:
            break
        pos += step
    if data_size_pos < 0:
        return audio_bytes
    actual_riff = len(audio_bytes) - 8
    actual_data = len(audio_bytes) - (data_size_pos + 4)
    if (
        riff_size == 0xFFFFFFFF
        or riff_size != actual_riff
        or data_size_val == 0xFFFFFFFF
        or data_size_val != actual_data
    ):
        buf = bytearray(audio_bytes)
        struct.pack_into("<I", buf, 4, actual_riff)
        struct.pack_into("<I", buf, data_size_pos, actual_data)
        return bytes(buf)
    return audio_bytes


_MP3_SR_TABLE = {
    3: (44100, 48000, 32000),
    2: (22050, 24000, 16000),
    0: (11025, 12000, 8000),
}
_MP3_BR_V1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_MP3_BR_V2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)


def compute_audio_duration_sec(audio_bytes: bytes, mime_type: str = "") -> float:
    """Compute accurate audio duration in seconds from WAV chunks or MP3 MPEG frames."""
    if not audio_bytes:
        return 0.0
    mime_l = (mime_type or "").lower()
    if "wav" in mime_l or (len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE"):
        b = fix_wav_header(audio_bytes)
        pos = 12
        byte_rate = 0
        data_len = 0
        while pos + 8 <= len(b):
            cid = b[pos : pos + 4]
            csz = struct.unpack_from("<I", b, pos + 4)[0]
            if cid == b"fmt " and pos + 24 <= len(b):
                channels = struct.unpack_from("<H", b, pos + 10)[0]
                sample_rate = struct.unpack_from("<I", b, pos + 12)[0]
                byte_rate = struct.unpack_from("<I", b, pos + 16)[0]
                bits = struct.unpack_from("<H", b, pos + 22)[0]
                if byte_rate <= 0 and sample_rate > 0 and channels > 0 and bits > 0:
                    byte_rate = sample_rate * channels * (bits // 8)
            elif cid == b"data":
                data_len = min(csz, len(b) - (pos + 8))
            step = 8 + csz + (csz & 1)
            if step <= 8:
                break
            pos += step
        if byte_rate > 0 and data_len > 0:
            return round(data_len / byte_rate, 3)
        return 0.0

    if "mpeg" in mime_l or "mp3" in mime_l or audio_bytes[:3] == b"ID3" or (
        len(audio_bytes) >= 2 and audio_bytes[0] == 0xFF and (audio_bytes[1] & 0xE0) == 0xE0
    ):
        b = audio_bytes
        pos = 0
        total_sec = 0.0
        n = len(b)
        while pos + 4 <= n:
            if pos + 10 <= n and b[pos : pos + 3] == b"ID3":
                sz = (
                    ((b[pos + 6] & 0x7F) << 21)
                    | ((b[pos + 7] & 0x7F) << 14)
                    | ((b[pos + 8] & 0x7F) << 7)
                    | (b[pos + 9] & 0x7F)
                )
                pos += 10 + sz
                continue
            if b[pos] == 0xFF and (b[pos + 1] & 0xE0) == 0xE0:
                ver = (b[pos + 1] >> 3) & 3
                lay = (b[pos + 1] >> 1) & 3
                bri = (b[pos + 2] >> 4) & 15
                sri = (b[pos + 2] >> 2) & 3
                pad = (b[pos + 2] >> 1) & 1
                if ver in _MP3_SR_TABLE and lay == 1 and 0 < bri < 15 and sri < 3:
                    sr = _MP3_SR_TABLE[ver][sri]
                    br = (_MP3_BR_V1[bri] if ver == 3 else _MP3_BR_V2[bri]) * 1000
                    spf = 1152 if ver == 3 else 576
                    flen = int((spf // 8) * br / sr) + pad
                    if flen >= 4 and pos + flen <= n:
                        total_sec += spf / sr
                        pos += flen
                        continue
            pos += 1
        return round(total_sec, 3)
    return 0.0


def _doubao_auth_hint(message: str) -> str:
    lower = message.lower()
    if any(k in lower for k in ("401", "403", "invalid", "key", "auth", "resource", "permission", "unauthorized")):
        return (
            f"{message}\n"
            "（排查提示：请确认密钥来自火山引擎「豆包语音 / 语音技术」控制台而非火山方舟 Ark 对话 Key；"
            "并检查 Resource ID 是否与所选音色版本一致，例如 2.0 音色用 seed-tts-2.0，1.0 音色用 seed-tts-1.0 或 volc.service_type.10029）"
        )
    return message


def _synth_doubao_v3(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    endpoint = str(pcfg.get("endpoint") or PROVIDER_DEFAULTS["doubao_v3"]["endpoint"]).strip()
    resource_id = str(pcfg.get("resource_id") or "seed-tts-2.0").strip()
    voice = str(pcfg.get("voice") or "zh_female_xiaohe_uranus_bigtts").strip()
    auth_mode = str(pcfg.get("auth_mode") or "api_key").strip()

    headers = {
        "X-Api-Resource-Id": resource_id,
        "X-Api-Request-Id": str(uuid.uuid4()),
    }
    if auth_mode == "app_token":
        app_id = str(pcfg.get("app_id", "")).strip()
        access_token = str(pcfg.get("access_token", "")).strip()
        if not app_id or not access_token:
            raise ValueError("请先填写豆包语音 V3 的 AppID 与 Access Token。")
        headers["X-Api-App-Key"] = app_id
        headers["X-Api-Access-Key"] = access_token
    else:
        api_key = str(pcfg.get("api_key", "")).strip()
        if not api_key:
            raise ValueError("请先填写豆包语音 V3 的 API Key（X-Api-Key）。")
        headers["X-Api-Key"] = api_key

    speech_rate = max(-50, min(100, int(round((speed - 1.0) * 50))))
    payload = {
        "user": {"uid": "agy-voice-reader"},
        "req_params": {
            "text": text,
            "speaker": voice,
            "audio_params": {
                "format": "mp3",
                "sample_rate": 24000,
                "speech_rate": speech_rate,
                "loudness_rate": 0,
            },
        },
    }

    audio_buf = bytearray()
    try:
        with _open_http(endpoint, headers, payload, timeout=60) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                code = chunk.get("code")
                if code not in (0, 20000000, None):
                    raise RuntimeError(f"豆包 TTS 错误 (code={code}): {chunk.get('message', '')}")
                b64 = chunk.get("data")
                if b64:
                    audio_buf.extend(base64.b64decode(b64))
                if code == 20000000:
                    break
    except RuntimeError as exc:
        raise RuntimeError(_doubao_auth_hint(str(exc))) from exc

    if not audio_buf:
        raise RuntimeError("豆包 TTS 未返回有效音频数据，请检查音色 ID 与 Resource ID 是否匹配。")
    return bytes(audio_buf), "audio/mpeg"


def _synth_doubao_v1(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    endpoint = str(pcfg.get("endpoint") or "https://openspeech.bytedance.com/api/v1/tts").strip()
    app_id = str(pcfg.get("app_id", "")).strip()
    access_token = str(pcfg.get("access_token", "")).strip()
    cluster = str(pcfg.get("cluster") or "volcano_tts").strip()
    voice = str(pcfg.get("voice") or "BV001_streaming").strip()
    if not app_id or not access_token:
        raise ValueError("请先填写豆包语音 V1 的 AppID 与 Access Token。")

    headers = {"Authorization": f"Bearer;{access_token}"}
    payload = {
        "app": {"appid": app_id, "token": access_token, "cluster": cluster},
        "user": {"uid": "agy-voice-reader"},
        "audio": {
            "voice_type": voice,
            "encoding": "mp3",
            "speed_ratio": max(0.5, min(2.0, speed)),
        },
        "request": {
            "reqid": str(uuid.uuid4()),
            "text": text,
            "operation": "query",
        },
    }
    try:
        with _open_http(endpoint, headers, payload, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except RuntimeError as exc:
        raise RuntimeError(_doubao_auth_hint(str(exc))) from exc

    if data.get("code") != 3000 or not data.get("data"):
        raise RuntimeError(_doubao_auth_hint(f"豆包 V1 错误 (code={data.get('code')}): {data.get('message', '')}"))
    return base64.b64decode(data["data"]), "audio/mpeg"


def _synth_openai_compat(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    base_url = str(pcfg.get("base_url") or "https://api.openai.com/v1").strip().rstrip("/")
    api_key = str(pcfg.get("api_key", "")).strip()
    model = str(pcfg.get("model") or "gpt-4o-mini-tts").strip()
    voice = str(pcfg.get("voice") or "alloy").strip()
    is_local = "127.0.0.1" in base_url or "localhost" in base_url
    if not api_key and not is_local:
        raise ValueError("请先填写 OpenAI 兼容接口的 API Key。")

    endpoint = base_url if base_url.endswith("/audio/speech") else f"{base_url}/audio/speech"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "voice": voice,
        "input": text,
        "response_format": "mp3",
        "speed": max(0.25, min(4.0, speed)),
    }
    with _open_http(endpoint, headers, payload, timeout=60) as resp:
        audio = resp.read()
        ctype = resp.headers.get("Content-Type", "audio/mpeg")
    if not audio:
        raise RuntimeError("OpenAI 兼容接口返回空音频。")
    mime = "audio/wav" if "wav" in ctype else "audio/mpeg"
    return audio, mime


def _synth_minimax(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    endpoint = str(pcfg.get("endpoint") or "https://api.minimaxi.com/v1/t2a_v2").strip()
    api_key = str(pcfg.get("api_key", "")).strip()
    model = str(pcfg.get("model") or "speech-02-hd").strip()
    voice = str(pcfg.get("voice") or "female-shaonv").strip()
    if not api_key:
        raise ValueError("请先填写 MiniMax API Key。")

    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "model": model,
        "text": text,
        "stream": False,
        "output_format": "hex",
        "voice_setting": {
            "voice_id": voice,
            "speed": max(0.5, min(2.0, speed)),
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {
            "sample_rate": 32000,
            "bitrate": 128000,
            "format": "mp3",
            "channel": 1,
        },
    }
    with _open_http(endpoint, headers, payload, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    base_resp = data.get("base_resp", {})
    if base_resp and base_resp.get("status_code") not in (0, None):
        raise RuntimeError(f"MiniMax 错误 ({base_resp.get('status_code')}): {base_resp.get('status_msg', '')}")
    hex_audio = (data.get("data") or {}).get("audio")
    if not hex_audio:
        raise RuntimeError("MiniMax 未返回音频数据。")
    return bytes.fromhex(hex_audio), "audio/mpeg"


def _synth_fish_audio(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    endpoint = str(pcfg.get("endpoint") or "https://api.fish.audio/v1/tts").strip()
    api_key = str(pcfg.get("api_key", "")).strip()
    model = str(pcfg.get("model") or "s2.1-pro").strip()
    voice = str(pcfg.get("voice", "")).strip()
    if not api_key:
        raise ValueError("请先填写 Fish Audio API Key。")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "model": model,
    }
    payload: dict[str, Any] = {
        "text": text,
        "format": "mp3",
        "prosody": {"speed": max(0.5, min(2.0, speed))},
    }
    if voice:
        payload["reference_id"] = voice
    with _open_http(endpoint, headers, payload, timeout=60) as resp:
        audio = resp.read()
    if not audio:
        raise RuntimeError("Fish Audio 返回空音频。")
    return audio, "audio/mpeg"


def _synth_elevenlabs(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    base_url = str(pcfg.get("base_url") or "https://api.elevenlabs.io").strip().rstrip("/")
    api_key = str(pcfg.get("api_key", "")).strip()
    model = str(pcfg.get("model") or "eleven_multilingual_v2").strip()
    voice = str(pcfg.get("voice") or "21m00Tcm4TlvDq8ikWAM").strip()
    if not api_key:
        raise ValueError("请先填写 ElevenLabs API Key。")

    endpoint = f"{base_url}/v1/text-to-speech/{urllib.parse.quote(voice)}"
    headers = {
        "xi-api-key": api_key,
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": model,
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": max(0.7, min(1.2, speed))},
    }
    with _open_http(endpoint, headers, payload, timeout=60) as resp:
        audio = resp.read()
    if not audio:
        raise RuntimeError("ElevenLabs 返回空音频。")
    return audio, "audio/mpeg"


def _synth_gemini_tts(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    base_url = str(pcfg.get("base_url") or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
    api_key = str(pcfg.get("api_key", "")).strip()
    model = str(pcfg.get("model") or "gemini-2.5-flash-preview-tts").strip()
    voice = str(pcfg.get("voice") or "Kore").strip()
    if not api_key:
        raise ValueError("请先填写 Gemini API Key。")

    endpoint = f"{base_url}/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(api_key)}"
    prompt_text = text if abs(speed - 1.0) < 0.05 else f"[Speaking pace: {speed:.2f}x]\n{text}"
    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice}
                }
            },
        },
    }
    with _open_http(endpoint, {}, payload, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    for cand in data.get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                raw = base64.b64decode(inline["data"])
                mime = str(inline.get("mimeType") or inline.get("mime_type") or "audio/pcm")
                if "pcm" in mime.lower() or "l16" in mime.lower():
                    rate_match = re.search(r"rate=(\d+)", mime)
                    rate = int(rate_match.group(1)) if rate_match else 24000
                    return wrap_pcm_wav(raw, sample_rate=rate), "audio/wav"
                return raw, mime

    raise RuntimeError("Gemini TTS 未返回音频数据，请检查模型名称与 API Key 权限。")


def _synth_deepseek_tts(text: str, speed: float, pcfg: dict[str, Any]) -> tuple[bytes, str]:
    endpoint = str(pcfg.get("endpoint") or "https://api.deepseek.com/v1/tools/tts").strip()
    api_key = str(pcfg.get("api_key", "")).strip()
    voice = str(pcfg.get("voice") or "stella").strip()
    fmt = str(pcfg.get("format") or "wav").strip().lower()
    if fmt not in ("wav", "pcm"):
        fmt = "wav"
    if not api_key:
        raise ValueError("请先填写 DeepSeek API Key。")

    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "text": text,
        "voice_id": voice,
        "format": fmt,
        "filter_markdown": bool(pcfg.get("filter_markdown", True)),
    }
    with _open_http(endpoint, headers, payload, timeout=60) as resp:
        audio = resp.read()
        ctype = str(resp.headers.get("Content-Type", "")).lower()
    if not audio:
        raise RuntimeError("DeepSeek TTS 返回空音频。")
    if fmt == "pcm" or "pcm" in ctype or "l16" in ctype:
        return wrap_pcm_wav(audio, sample_rate=24000), "audio/wav"
    return audio, "audio/wav"


ADAPTERS = {
    "deepseek_tts": _synth_deepseek_tts,
    "doubao_v3": _synth_doubao_v3,
    "doubao_v1": _synth_doubao_v1,
    "openai_compat": _synth_openai_compat,
    "minimax": _synth_minimax,
    "fish_audio": _synth_fish_audio,
    "elevenlabs": _synth_elevenlabs,
    "gemini_tts": _synth_gemini_tts,
}


def _synthesize_single_profile(
    text: str,
    speed: float,
    profile: dict[str, Any],
    cache: AudioCache | None,
    bypass_cache: bool,
) -> dict[str, Any]:
    ptype = profile["provider_type"]
    adapter = ADAPTERS.get(ptype)
    if not adapter:
        raise ValueError(f"不支持的 TTS 引擎：{ptype}")

    settings = profile.get("settings") or {}
    voice = str(settings.get("voice", "")).strip()
    model_or_res = str(settings.get("model") or settings.get("resource_id") or settings.get("cluster") or "")
    native_speed = 1.0 if ptype == "deepseek_tts" else speed
    cache_key = AudioCache.make_key(ptype, text, voice, native_speed, model_or_res)

    if cache and not bypass_cache:
        hit = cache.get(cache_key)
        if hit is not None:
            audio_bytes, mime_type = hit
            return {
                "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                "mime_type": mime_type,
                "size_bytes": len(audio_bytes),
                "duration_sec": compute_audio_duration_sec(audio_bytes, mime_type),
                "cached": True,
                "native_speed": native_speed,
                "provider": ptype,
                "profile_id": profile["id"],
                "profile_name": profile["name"],
                "voice": voice,
            }

    t0 = time.monotonic()
    audio_bytes, mime_type = adapter(text, speed, settings)
    if "wav" in mime_type.lower() or audio_bytes[:4] == b"RIFF":
        audio_bytes = fix_wav_header(audio_bytes)
    latency_ms = int((time.monotonic() - t0) * 1000)
    if cache:
        cache.put(cache_key, audio_bytes, mime_type)

    return {
        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
        "mime_type": mime_type,
        "size_bytes": len(audio_bytes),
        "duration_sec": compute_audio_duration_sec(audio_bytes, mime_type),
        "cached": False,
        "native_speed": native_speed,
        "latency_ms": latency_ms,
        "provider": ptype,
        "profile_id": profile["id"],
        "profile_name": profile["name"],
        "voice": voice,
    }


def synthesize_with_failover(
    text: str,
    cfg: dict[str, Any],
    cache: AudioCache | None = None,
    failover_tracker: FailoverTracker | None = None,
    speed_override: float | None = None,
    profile_id_override: str | None = None,
    bypass_cache: bool = False,
) -> dict[str, Any]:
    text = text.strip()
    if not text:
        raise ValueError("待朗读文本为空。")

    speed = float(speed_override if speed_override is not None else cfg.get("speed", 1.0))
    primary_id = cfg.get("primary_profile_id", "")

    if profile_id_override:
        prof = get_profile_by_id(cfg, profile_id_override)
        if not prof:
            raise ValueError(f"未找到指定配置：{profile_id_override}")
        res = _synthesize_single_profile(text, speed, prof, cache, bypass_cache)
        res["is_fallback"] = prof["id"] != primary_id
        res["failover_events"] = []
        return res

    chain = get_ordered_profiles(cfg, only_enabled_configured=True)
    if not chain:
        raise ValueError("尚未配置可用的 TTS API 密钥，请先在「音色配置」页填写主 API。")

    ready: list[dict[str, Any]] = []
    cooled: list[dict[str, Any]] = []
    for p in chain:
        if failover_tracker and failover_tracker.get_cooldown(p["id"]) is not None:
            cooled.append(p)
        else:
            ready.append(p)

    if cache and not bypass_cache and ready:
        top = ready[0]
        settings = top.get("settings") or {}
        voice = str(settings.get("voice", "")).strip()
        model_or_res = str(settings.get("model") or settings.get("resource_id") or settings.get("cluster") or "")
        native_speed = 1.0 if top["provider_type"] == "deepseek_tts" else speed
        key = AudioCache.make_key(top["provider_type"], text, voice, native_speed, model_or_res)
        hit = cache.get(key)
        if hit is not None:
            audio_bytes, mime_type = hit
            return {
                "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                "mime_type": mime_type,
                "size_bytes": len(audio_bytes),
                "duration_sec": compute_audio_duration_sec(audio_bytes, mime_type),
                "cached": True,
                "native_speed": native_speed,
                "provider": top["provider_type"],
                "profile_id": top["id"],
                "profile_name": top["name"],
                "voice": voice,
                "is_fallback": top["id"] != primary_id,
                "failover_events": [],
            }

    failover_events: list[dict[str, str]] = []
    cooldown_mins = int(cfg.get("failover_cooldown_minutes", 10) or 10)
    failover_any = bool(cfg.get("failover_on_any_error", True))

    for prof in ready + cooled:
        try:
            res = _synthesize_single_profile(text, speed, prof, cache, bypass_cache)
            if failover_tracker:
                failover_tracker.clear_profile(prof["id"])
            res["is_fallback"] = prof["id"] != primary_id
            res["failover_events"] = failover_events
            return res
        except Exception as exc:
            err_str = str(exc)
            kind = classify_error(err_str)
            if kind == "error" and not failover_any:
                raise
            cd_sec = cooldown_mins * 60 if kind in ("quota", "auth") else 120
            if failover_tracker:
                failover_tracker.mark_failed(prof["id"], prof["name"], err_str, kind, cd_sec)
            failover_events.append(
                {
                    "profile_id": prof["id"],
                    "profile_name": prof["name"],
                    "kind": kind,
                    "error": err_str,
                }
            )

    summary = "\n".join(f"- {e['profile_name']}: {e['error']}" for e in failover_events)
    raise RuntimeError(f"主 API 及所有副 API 均调用失败：\n{summary}")
