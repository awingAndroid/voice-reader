"""MCP server & SEP-1865 MCP App host for AGY Voice Reader."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

from transcript_store import (
    Store,
    clean_for_speech,
    get_quick_roots,
    list_directory,
    match_clipboard_to_conversation_reply,
    read_document,
    split_text_chunks,
)
from tts_providers import (
    PROVIDER_CATALOG,
    PROVIDER_DEFAULTS,
    AudioCache,
    ConfigManager,
    FailoverTracker,
    get_primary_profile,
    is_any_profile_configured,
    synthesize_with_failover,
)
from win_helpers import (
    get_clipboard_sequence,
    is_background_player_running,
    is_floating_bar_running,
    launch_floating_bar,
    read_clipboard_text,
    stop_background_player,
    stop_floating_bar,
)

HERE = Path(__file__).resolve().parent
APP_URI = "ui://voice-reader/app.html"
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
SAFE_CID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
TRIGGER_TTL_SEC = 86400.0


def _load_app_html() -> str:
    override = os.environ.get("VOICE_READER_APP_HTML", "").strip()
    html_path = Path(override) if override else (HERE / "dist" / "app.html")
    if not html_path.is_file():
        raise FileNotFoundError(f"前端资源不存在：{html_path}")
    return html_path.read_text(encoding="utf-8")


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _atomic_claim_trigger(trig_path: Path) -> dict[str, Any] | None:
    if not trig_path.is_file():
        return None
    claim = trig_path.with_suffix(f".claim.{os.getpid()}.tmp")
    try:
        os.replace(trig_path, claim)
    except OSError:
        return None
    try:
        data = json.loads(claim.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None
    finally:
        try:
            claim.unlink()
        except OSError:
            pass


def _list_pending_cids(data_dir: Path, now: float) -> list[str]:
    trig_dir = Path(data_dir) / "pending_triggers"
    if not trig_dir.is_dir():
        return []
    out: list[str] = []
    for p in trig_dir.glob("*.json"):
        if ".claim." in p.name:
            continue
        data = _read_json(p)
        cid = str(data.get("conversation_id", "")).strip()
        age = now - float(data.get("created_at", 0) or 0)
        if not cid or age > TRIGGER_TTL_SEC:
            try:
                p.unlink()
            except OSError:
                pass
            continue
        out.append(cid)
    return out


def _tool_definitions() -> list[dict[str, Any]]:
    app_only = {"ui": {"visibility": ["app"]}}
    return [
        {
            "name": "open_reader",
            "title": "语音朗读",
            "description": (
                "在 AGY 侧边栏或全局视图打开常驻语音朗读面板，支持按对话隔离的自动朗读、复制即读、"
                "本地文档朗读以及主/副 TTS API 自动续力。所有参数均为可选。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tab": {
                        "type": "string",
                        "enum": ["chat", "doc", "custom", "settings"],
                        "description": "初始打开的标签页：chat(对话)、doc(文档)、custom(自由文本)、settings(音色配置)",
                    },
                    "conversation_key": {
                        "type": "string",
                        "description": "可选：指定要加载的会话 key",
                    },
                    "file_path": {
                        "type": "string",
                        "description": "可选：指定要直接加载朗读的本地文档绝对路径",
                    },
                    "text": {
                        "type": "string",
                        "description": "可选：直接填入自由文本页的待朗读文本",
                    },
                },
                "additionalProperties": False,
            },
            "_meta": {
                "ui": {"resourceUri": APP_URI},
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {"type": "aux_pane", "title": "语音朗读"},
                        {"type": "global", "title": "语音朗读"},
                    ]
                },
            },
        },
        {
            "name": "reader_list_conversations",
            "title": "列出本地对话",
            "description": "App-only: list local top-level AGY conversations.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 50},
                },
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_get_messages",
            "title": "读取对话消息",
            "description": "App-only: load visible turns for a conversation.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "max_messages": {"type": "integer", "default": 200},
                },
                "required": ["key"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_get_quick_roots",
            "title": "获取常用目录",
            "description": "App-only: get quick directory roots for document browsing.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": app_only,
        },
        {
            "name": "reader_list_directory",
            "title": "浏览本地目录",
            "description": "App-only: list directories and readable documents.",
            "inputSchema": {
                "type": "object",
                "properties": {"dir_path": {"type": "string"}},
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_read_document",
            "title": "读取本地文档",
            "description": "App-only: read and split a local document into paragraphs.",
            "inputSchema": {
                "type": "object",
                "properties": {"file_path": {"type": "string"}},
                "required": ["file_path"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_get_config",
            "title": "读取朗读配置",
            "description": "App-only: get TTS provider catalog, profile chain config, failover status, and cache stats.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": app_only,
        },
        {
            "name": "reader_save_config",
            "title": "保存朗读配置",
            "description": "App-only: persist TTS profile chain and reader settings locally.",
            "inputSchema": {
                "type": "object",
                "properties": {"config": {"type": "object"}},
                "required": ["config"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_toggle_conv_auto_read",
            "title": "切换指定对话自动朗读",
            "description": "App-only: enable or disable auto-read for a specific conversation ID.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "conversation_id": {"type": "string"},
                    "enabled": {"type": "boolean"},
                },
                "required": ["conversation_id", "enabled"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_prepare_chunks",
            "title": "清洗并切分朗读文本",
            "description": "App-only: clean thinking/Markdown/code and split text into TTS chunks.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "skip_code": {"type": "boolean"},
                    "strip_markdown": {"type": "boolean"},
                    "strip_thinking": {"type": "boolean"},
                    "chunk_size": {"type": "integer"},
                    "source": {"type": "string"},
                    "conversation_id": {"type": "string"},
                    "claim_audio": {"type": "boolean"},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_synthesize_chunk",
            "title": "合成单段语音",
            "description": "App-only: synthesize a single text chunk with automatic primary->backup failover.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "profile_id": {"type": "string"},
                    "speed": {"type": "number"},
                    "bypass_cache": {"type": "boolean"},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_test_connection",
            "title": "测试 TTS 连通性并试听",
            "description": "App-only: save draft config optionally and test a specific profile or primary chain.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "config": {"type": "object"},
                    "profile_id": {"type": "string"},
                    "sample_text": {"type": "string"},
                },
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_clear_cache",
            "title": "清空音频缓存",
            "description": "App-only: clear local audio cache files.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": app_only,
        },
        {
            "name": "reader_poll_live_state",
            "title": "轮询实时状态",
            "description": "App-only: per-conversation heartbeat, trigger, clipboard delta, and failover state.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "selected_conversation_id": {"type": "string"},
                    "panel_id": {"type": "string"},
                    "last_clipboard_seq": {"type": "integer"},
                    "last_trigger_id": {"type": "string"},
                    "check_clipboard": {"type": "boolean"},
                    "is_visible": {"type": "boolean"},
                    "claim_focus": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_floating_bar",
            "title": "控制桌面悬浮栏",
            "description": "App-only: start, stop, or check status of the native floating mini-bar.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["start", "stop", "status"],
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "reader_reset_failover",
            "title": "重置主副 API 冷却状态",
            "description": "App-only: clear cooldowns and restore primary TTS profile.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": app_only,
        },
        {
            "name": "reader_stop_background",
            "title": "停止后台自动朗读",
            "description": "App-only: stop detached background audio player if running.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "_meta": app_only,
        },
        {
            "name": "reader_global_control",
            "title": "全局朗读控制与实时音量",
            "description": "App-only: global pause/resume, emergency stop-all, and live volume/mute control.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["pause", "resume", "toggle_pause", "stop_all", "set_volume"],
                    },
                    "volume": {"type": "number"},
                    "muted": {"type": "boolean"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
    ]


class VoiceReaderRuntime:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.store = Store()
        self.config_mgr = ConfigManager(self.data_dir)
        self.cache = AudioCache(self.data_dir)
        self.failover = FailoverTracker(self.data_dir)
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._ctrl_lock = threading.Lock()
        self._panel_last_read_hash: dict[str, str] = {}
        self._last_consumed_clip_seq: int | None = None
        self._last_focus_cid: str = ""

    def _get_global_control(self) -> dict[str, Any]:
        ctrl_path = self.data_dir / "global_control.json"
        data = _read_json(ctrl_path)
        if not data:
            cfg = self.config_mgr.load()
            data = {
                "volume": float(cfg.get("volume", 1.0) if cfg.get("volume") is not None else 1.0),
                "muted": bool(cfg.get("muted", False)),
                "paused": False,
                "stop_epoch": 0,
                "updated_at": time.time(),
            }
            _atomic_write_json(ctrl_path, data)
        return {
            "volume": max(0.0, min(1.0, float(data.get("volume", 1.0) if data.get("volume") is not None else 1.0))),
            "muted": bool(data.get("muted", False)),
            "paused": bool(data.get("paused", False)),
            "stop_epoch": int(data.get("stop_epoch", 0) or 0),
            "updated_at": float(data.get("updated_at", 0) or 0),
        }

    def _save_global_control(self, ctrl: dict[str, Any]) -> dict[str, Any]:
        clean = {
            "volume": max(0.0, min(1.0, float(ctrl.get("volume", 1.0) if ctrl.get("volume") is not None else 1.0))),
            "muted": bool(ctrl.get("muted", False)),
            "paused": bool(ctrl.get("paused", False)),
            "stop_epoch": int(ctrl.get("stop_epoch", 0) or 0),
            "updated_at": time.time(),
        }
        _atomic_write_json(self.data_dir / "global_control.json", clean)
        return clean

    def _record_play_history(self, source: str, conversation_id: str, cleaned: str) -> None:
        if not cleaned:
            return
        hist_path = self.data_dir / "play_history.json"
        try:
            items = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.is_file() else []
            if not isinstance(items, list):
                items = []
        except Exception:
            items = []
        items.append(
            {
                "ts": time.time(),
                "source": source or "unknown",
                "conversation_id": conversation_id or "",
                "chars": len(cleaned),
                "preview": cleaned[:60],
            }
        )
        items = items[-10:]
        tmp = hist_path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, hist_path)

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "open_reader":
            cfg = self.config_mgr.load()
            primary = get_primary_profile(cfg)
            configured = is_any_profile_configured(cfg)
            auto_count = len(cfg.get("auto_read_conversation_ids") or [])
            launch = {
                "tab": args.get("tab") or ("doc" if args.get("file_path") else ("custom" if args.get("text") else "chat")),
                "conversation_key": args.get("conversation_key", ""),
                "file_path": args.get("file_path", ""),
                "text": args.get("text", ""),
                "primary_profile_name": primary.get("name", ""),
                "active_provider": primary.get("provider_type", "doubao_v3"),
                "configured": configured,
                "auto_read_count": auto_count,
                "copy_auto_read": bool(cfg.get("copy_auto_read", False)),
            }
            summary = (
                f"已打开语音朗读面板（主 API：{primary.get('name', '默认')}，"
                f"密钥状态：{'已配置' if configured else '未配置，请在面板「音色配置」填写'}）。"
            )
            return {
                "content": [{"type": "text", "text": summary}],
                "structuredContent": launch,
            }

        if name == "reader_list_conversations":
            with self._lock:
                sessions = self.store.scan(
                    query=str(args.get("query", "")),
                    limit=int(args.get("limit", 50) or 50),
                    include_children=False,
                )
                warnings = list(self.store.warnings)
            return _app_ok({"sessions": sessions, "warnings": warnings})

        if name == "reader_get_messages":
            with self._lock:
                data = self.store.get_messages(
                    key=str(args["key"]),
                    max_messages=int(args.get("max_messages", 200) or 200),
                )
            return _app_ok(data)

        if name == "reader_get_quick_roots":
            cfg = self.config_mgr.load()
            extra = [cfg.get("last_doc_dir", "")]
            return _app_ok({"roots": get_quick_roots(extra)})

        if name == "reader_list_directory":
            dir_path = str(args.get("dir_path", "")).strip()
            if not dir_path:
                cfg = self.config_mgr.load()
                dir_path = cfg.get("last_doc_dir") or str(Path.home())
            data = list_directory(dir_path)
            self.config_mgr.save({"last_doc_dir": data["path"]})
            return _app_ok(data)

        if name == "reader_read_document":
            data = read_document(str(args["file_path"]))
            self.config_mgr.save({"last_doc_dir": str(Path(data["path"]).parent)})
            return _app_ok(data)

        if name == "reader_get_config":
            cfg = self.config_mgr.load()
            return _app_ok(
                {
                    "config": cfg,
                    "catalog": PROVIDER_CATALOG,
                    "provider_defaults": PROVIDER_DEFAULTS,
                    "cache": self.cache.stats(),
                    "configured": is_any_profile_configured(cfg),
                    "failover_status": self.failover.get_status(cfg),
                }
            )

        if name == "reader_save_config":
            saved = self.config_mgr.save(dict(args.get("config") or {}))
            return _app_ok(
                {
                    "config": saved,
                    "configured": is_any_profile_configured(saved),
                    "cache": self.cache.stats(),
                    "failover_status": self.failover.get_status(saved),
                }
            )

        if name == "reader_toggle_conv_auto_read":
            cid = str(args.get("conversation_id", "")).strip()
            enabled = bool(args.get("enabled", False))
            with self._poll_lock:
                cfg = self.config_mgr.load()
                ids = [x for x in (cfg.get("auto_read_conversation_ids") or []) if x]
                if cid == "__all__" and not enabled:
                    ids = []
                elif SAFE_CID_RE.fullmatch(cid):
                    if enabled:
                        if cid not in ids:
                            ids.append(cid)
                    else:
                        ids = [x for x in ids if x != cid]
                else:
                    raise ValueError("无效的会话 ID。")
                saved = self.config_mgr.save({"auto_read_conversation_ids": ids})
            return _app_ok(
                {
                    "config": saved,
                    "auto_read_conversation_ids": saved["auto_read_conversation_ids"],
                    "enabled": cid in saved["auto_read_conversation_ids"],
                }
            )

        if name == "reader_prepare_chunks":
            cfg = self.config_mgr.load()
            skip_code = cfg["skip_code"] if args.get("skip_code") is None else bool(args["skip_code"])
            strip_md = cfg["strip_markdown"] if args.get("strip_markdown") is None else bool(args["strip_markdown"])
            strip_think = cfg["strip_thinking"] if args.get("strip_thinking") is None else bool(args["strip_thinking"])
            chunk_size = int(args.get("chunk_size") or cfg.get("chunk_size", 140))
            cleaned = clean_for_speech(
                str(args["text"]),
                skip_code=skip_code,
                strip_markdown=strip_md,
                strip_thinking=strip_think,
            )
            chunks = split_text_chunks(cleaned, max_chars=chunk_size)
            self._record_play_history(
                str(args.get("source") or ""),
                str(args.get("conversation_id") or ""),
                cleaned,
            )
            global_ctrl = None
            if args.get("claim_audio") and chunks:
                with self._ctrl_lock:
                    ctrl = self._get_global_control()
                    ctrl["stop_epoch"] = int(ctrl.get("stop_epoch", 0) or 0) + 1
                    ctrl["paused"] = False
                    global_ctrl = self._save_global_control(ctrl)
                stop_background_player(self.data_dir)
            return _app_ok(
                {
                    "cleaned_text": cleaned,
                    "chunks": chunks,
                    "count": len(chunks),
                    "global_control": global_ctrl,
                }
            )

        if name == "reader_synthesize_chunk":
            cfg = self.config_mgr.load()
            result = synthesize_with_failover(
                text=str(args["text"]),
                cfg=cfg,
                cache=self.cache,
                failover_tracker=self.failover,
                speed_override=args.get("speed"),
                profile_id_override=args.get("profile_id"),
                bypass_cache=bool(args.get("bypass_cache", False)),
            )
            return _app_ok({**result, "failover_status": self.failover.get_status(cfg)})

        if name == "reader_test_connection":
            if isinstance(args.get("config"), dict):
                cfg = self.config_mgr.save(args["config"])
            else:
                cfg = self.config_mgr.load()
            sample = str(args.get("sample_text") or "你好，语音朗读面板已连接成功，现在开始为你朗读。")
            profile_id = str(args.get("profile_id") or "").strip() or None
            result = synthesize_with_failover(
                text=sample,
                cfg=cfg,
                cache=self.cache,
                failover_tracker=self.failover,
                profile_id_override=profile_id,
                bypass_cache=True,
            )
            return _app_ok(
                {
                    **result,
                    "cache": self.cache.stats(),
                    "failover_status": self.failover.get_status(cfg),
                }
            )

        if name == "reader_clear_cache":
            cleared = self.cache.clear()
            return _app_ok({**cleared, "cache": self.cache.stats()})

        if name == "reader_poll_live_state":
            with self._poll_lock:
                now = time.time()
                selected_cid = str(args.get("selected_conversation_id") or "").strip()
                panel_id = str(args.get("panel_id") or "default").strip()
                is_visible = True if args.get("is_visible") is None else bool(args.get("is_visible"))
                claim_focus = bool(args.get("claim_focus", False))

                # Maintain per-conversation panel heartbeats only when visible
                hb_path = self.data_dir / "panel_heartbeats.json"
                heartbeats = _read_json(hb_path)
                heartbeats = {
                    k: v
                    for k, v in heartbeats.items()
                    if isinstance(v, dict) and (now - float(v.get("ts", 0) or 0)) <= 30.0
                }
                if selected_cid and SAFE_CID_RE.fullmatch(selected_cid):
                    if is_visible:
                        prev_hb = heartbeats.get(selected_cid) if isinstance(heartbeats.get(selected_cid), dict) else {}
                        focused_at = (
                            now
                            if (claim_focus or not prev_hb.get("visible"))
                            else float(prev_hb.get("focused_at", now) or now)
                        )
                        heartbeats[selected_cid] = {
                            "ts": now,
                            "panel_id": panel_id,
                            "visible": True,
                            "focused_at": focused_at,
                        }
                    elif (
                        selected_cid in heartbeats
                        and isinstance(heartbeats[selected_cid], dict)
                        and heartbeats[selected_cid].get("panel_id") == panel_id
                    ):
                        heartbeats[selected_cid]["visible"] = False
                _atomic_write_json(hb_path, heartbeats)

                # If user switched conversation focus in panel, silence prior conversation playback
                if is_visible and claim_focus and selected_cid and SAFE_CID_RE.fullmatch(selected_cid):
                    if self._last_focus_cid and self._last_focus_cid != selected_cid:
                        with self._ctrl_lock:
                            ctrl = self._get_global_control()
                            ctrl["stop_epoch"] = int(ctrl.get("stop_epoch", 0) or 0) + 1
                            ctrl["paused"] = False
                            self._save_global_control(ctrl)
                        stop_background_player(self.data_dir)
                    self._last_focus_cid = selected_cid

                # Clean up legacy v1.1.0 shared trigger file if present
                legacy_trig = self.data_dir / "pending_trigger.json"
                if legacy_trig.is_file():
                    try:
                        legacy_trig.unlink()
                    except OSError:
                        pass

                live = _read_json(self.data_dir / "live_state.json")

                pending_trigger = None
                if is_visible and selected_cid and SAFE_CID_RE.fullmatch(selected_cid):
                    trig_path = self.data_dir / "pending_triggers" / f"{selected_cid}.json"
                    if trig_path.is_file():
                        trig = _atomic_claim_trigger(trig_path)
                        if trig:
                            last_tid = str(args.get("last_trigger_id") or "")
                            age = now - float(trig.get("created_at", 0) or 0)
                            if (
                                trig.get("trigger_id")
                                and trig.get("trigger_id") != last_tid
                                and trig.get("conversation_id") == selected_cid
                                and age < TRIGGER_TTL_SEC
                            ):
                                pending_trigger = trig

                cfg = self.config_mgr.load()
                seq = get_clipboard_sequence()
                clipboard_text = ""
                if args.get("last_clipboard_seq") is None:
                    # Seed initial hash so voice IME temporary overwrite + restore never re-triggers old clipboard
                    init_clip = read_clipboard_text().strip()
                    if init_clip:
                        self._panel_last_read_hash[panel_id] = hashlib.sha256(
                            init_clip.encode("utf-8")
                        ).hexdigest()[:24]
                elif is_visible and args.get("check_clipboard"):
                    last_seq = int(args["last_clipboard_seq"])
                    if last_seq != seq and self._last_consumed_clip_seq != seq:
                        raw_clip = read_clipboard_text().strip()
                        if len(raw_clip) >= 2:
                            clip_hash = hashlib.sha256(raw_clip.encode("utf-8")).hexdigest()[:24]
                            if clip_hash != self._panel_last_read_hash.get(panel_id):
                                if cfg.get("copy_read_strict_match", True):
                                    with self._lock:
                                        matched = match_clipboard_to_conversation_reply(
                                            self.store, selected_cid, raw_clip
                                        )
                                    if matched:
                                        clipboard_text = matched[:60000]
                                        self._panel_last_read_hash[panel_id] = clip_hash
                                        self._last_consumed_clip_seq = seq
                                else:
                                    clipboard_text = raw_clip[:60000]
                                    self._panel_last_read_hash[panel_id] = clip_hash
                                    self._last_consumed_clip_seq = seq

                auto_ids = cfg.get("auto_read_conversation_ids") or []
                with self._ctrl_lock:
                    global_ctrl = self._get_global_control()
                pending_cids = _list_pending_cids(self.data_dir, now)
                bar_running = is_floating_bar_running(self.data_dir)
                ext_pb = None
                if bar_running:
                    pb_raw = _read_json(self.data_dir / "playback_state.json")
                    if pb_raw.get("active") and (now - float(pb_raw.get("updated_at", 0) or 0)) <= 120.0:
                        ext_pb = pb_raw
                return _app_ok(
                    {
                        "active_conversation_id": str(live.get("conversation_id", "")),
                        "auto_read_enabled_for_current": bool(selected_cid and selected_cid in auto_ids),
                        "auto_read_count": len(auto_ids),
                        "pending_trigger": pending_trigger,
                        "pending_count": len(pending_cids),
                        "pending_cids": pending_cids,
                        "clipboard_seq": seq,
                        "clipboard_text": clipboard_text,
                        "failover_status": self.failover.get_status(cfg),
                        "bg_playing": is_background_player_running(self.data_dir),
                        "floating_bar_running": bar_running,
                        "external_playback": ext_pb,
                        "global_control": global_ctrl,
                    }
                )

        if name == "reader_floating_bar":
            action = str(args.get("action") or "status").strip()
            if action == "start":
                launch_floating_bar(HERE, self.data_dir)
                time.sleep(0.25)
            elif action == "stop":
                stop_floating_bar(self.data_dir)
            elif action != "status":
                raise ValueError(f"未知操作：{action}")
            return _app_ok({"running": is_floating_bar_running(self.data_dir)})

        if name == "reader_global_control":
            action = str(args.get("action") or "").strip()
            with self._ctrl_lock:
                ctrl = self._get_global_control()
                if action == "set_volume":
                    if args.get("volume") is not None:
                        ctrl["volume"] = max(0.0, min(1.0, float(args["volume"])))
                    if args.get("muted") is not None:
                        ctrl["muted"] = bool(args["muted"])
                    self.config_mgr.save({"volume": ctrl["volume"], "muted": ctrl["muted"]})
                elif action == "pause":
                    ctrl["paused"] = True
                elif action == "resume":
                    ctrl["paused"] = False
                elif action == "toggle_pause":
                    ctrl["paused"] = not bool(ctrl.get("paused", False))
                elif action == "stop_all":
                    ctrl["stop_epoch"] = int(ctrl.get("stop_epoch", 0) or 0) + 1
                    ctrl["paused"] = False
                    trig_dir = self.data_dir / "pending_triggers"
                    if trig_dir.is_dir():
                        for p in trig_dir.glob("*.json"):
                            try:
                                p.unlink()
                            except OSError:
                                pass
                    for extra in ("bg_task.json", "pending_trigger.json"):
                        ep = self.data_dir / extra
                        if ep.is_file():
                            try:
                                ep.unlink()
                            except OSError:
                                pass
                    _atomic_write_json(
                        self.data_dir / "playback_state.json",
                        {"active": False, "updated_at": time.time()},
                    )
                    stop_background_player(self.data_dir)
                else:
                    raise ValueError(f"未知操作：{action}")
                saved_ctrl = self._save_global_control(ctrl)
            return _app_ok(
                {
                    "global_control": saved_ctrl,
                    "bg_playing": is_background_player_running(self.data_dir),
                }
            )

        if name == "reader_reset_failover":
            self.failover.clear()
            cfg = self.config_mgr.load()
            return _app_ok({"failover_status": self.failover.get_status(cfg)})

        if name == "reader_stop_background":
            stopped = stop_background_player(self.data_dir)
            return _app_ok(
                {
                    "stopped": stopped,
                    "bg_playing": is_background_player_running(self.data_dir),
                }
            )

        raise ValueError(f"未知工具：{name}")


def _app_ok(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "structuredContent": payload,
    }


def serve_stdio(data_dir: Path) -> None:
    runtime = VoiceReaderRuntime(data_dir)
    tools = _tool_definitions()
    write_lock = threading.Lock()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=6)

    def send(obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        with write_lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def handle_request(req: dict[str, Any]) -> None:
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        try:
            if method == "initialize":
                requested = params.get("protocolVersion", "2024-11-05")
                protocol = requested if requested in SUPPORTED_PROTOCOLS else "2024-11-05"
                result = {
                    "protocolVersion": protocol,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "voice-reader", "version": "3.0.0"},
                    "instructions": "使用 open_reader 打开常驻语音朗读面板。",
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": tools}
            elif method == "resources/list":
                result = {
                    "resources": [
                        {
                            "uri": APP_URI,
                            "name": "语音朗读面板",
                            "description": "AGY 常驻语音朗读交互界面",
                            "mimeType": "text/html;profile=mcp-app",
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                }
            elif method == "resources/read":
                uri = str(params.get("uri", ""))
                if uri != APP_URI:
                    send(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32002, "message": f"Resource not found: {uri}"},
                        }
                    )
                    return
                html = _load_app_html()
                result = {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": "text/html;profile=mcp-app",
                            "text": html,
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                }
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                arguments = dict(params.get("arguments") or {})
                try:
                    result = runtime.call_tool(tool_name, arguments)
                except Exception as exc:
                    result = {
                        "isError": True,
                        "content": [{"type": "text", "text": str(exc)}],
                    }
            else:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    }
                )
                return

            send({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as exc:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32603, "message": f"Internal error: {exc}"},
                }
            )

    futures: list[concurrent.futures.Future[Any]] = []
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(req, dict) or "id" not in req:
                continue
            fut = executor.submit(handle_request, req)
            futures.append(fut)
            futures = [f for f in futures if not f.done()]
    finally:
        executor.shutdown(wait=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="AGY Voice Reader MCP Server")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path.home() / ".gemini/config/plugin-data/voice-reader",
    )
    args = parser.parse_args()
    serve_stdio(args.data_dir)


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.stdin:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    main()
