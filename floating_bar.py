"""Windows always-on-top mini floating bar & global hotkey controller for AGY Voice Reader."""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from transcript_store import Store, clean_for_speech, split_text_chunks  # noqa: E402
from tts_providers import (  # noqa: E402
    AudioCache,
    ConfigManager,
    FailoverTracker,
    is_any_profile_configured,
    synthesize_with_failover,
)
from win_helpers import (  # noqa: E402
    IS_WINDOWS,
    acquire_single_instance_mutex,
    apply_floating_window_styles,
    capture_selected_text,
    parse_hotkey_spec,
    play_audio_file_controlled,
    stop_background_player,
)

WM_HOTKEY = 0x0312
WM_APP = 0x8000
WM_RELOAD_HOTKEYS = WM_APP + 1
TRIGGER_TTL_SEC = 86400.0


def _atomic_write_json(path: Path, data: Any) -> None:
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


def atomic_claim_trigger(trig_path: Path) -> dict[str, Any] | None:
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


def list_valid_pending_triggers(data_dir: Path, now: float | None = None) -> list[dict[str, Any]]:
    now = now or time.time()
    trig_dir = Path(data_dir) / "pending_triggers"
    if not trig_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in trig_dir.glob("*.json"):
        if ".claim." in p.name:
            continue
        data = _read_json(p)
        if not data or not data.get("conversation_id"):
            continue
        age = now - float(data.get("created_at", 0) or 0)
        if age > TRIGGER_TTL_SEC:
            try:
                p.unlink()
            except OSError:
                pass
            continue
        data["_path"] = str(p)
        out.append(data)
    out.sort(key=lambda x: float(x.get("created_at", 0) or 0), reverse=True)
    return out


class HotkeyListenerThread(threading.Thread):
    """Dedicated Win32 message-loop thread for global hotkeys."""

    def __init__(self, action_queue: queue.Queue[str], initial_hotkeys: dict[str, str]):
        super().__init__(daemon=True)
        self.action_queue = action_queue
        self._hotkeys = dict(initial_hotkeys)
        self._lock = threading.Lock()
        self._tid: int | None = None
        self._stop_flag = False
        self._id_to_action: dict[int, str] = {}

    def update_hotkeys(self, hotkeys: dict[str, str]) -> None:
        with self._lock:
            if hotkeys == self._hotkeys:
                return
            self._hotkeys = dict(hotkeys)
            tid = self._tid
        if IS_WINDOWS and tid:
            ctypes.windll.user32.PostThreadMessageW(tid, WM_RELOAD_HOTKEYS, 0, 0)

    def stop(self) -> None:
        self._stop_flag = True
        with self._lock:
            tid = self._tid
        if IS_WINDOWS and tid:
            ctypes.windll.user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT

    def _register_all(self, user32: Any) -> None:
        for hk_id in list(self._id_to_action.keys()):
            user32.UnregisterHotKey(None, hk_id)
        self._id_to_action.clear()
        with self._lock:
            items = list(self._hotkeys.items())
        for idx, (action, spec) in enumerate(items, start=1):
            parsed = parse_hotkey_spec(spec)
            if not parsed:
                continue
            mod, vk = parsed
            if user32.RegisterHotKey(None, idx, mod, vk):
                self._id_to_action[idx] = action

    def run(self) -> None:
        if not IS_WINDOWS:
            return
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        msg = wintypes.MSG()
        # Force message queue creation before recording TID
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        with self._lock:
            self._tid = int(kernel32.GetCurrentThreadId())
        self._register_all(user32)

        while not self._stop_flag:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY:
                action = self._id_to_action.get(int(msg.wParam))
                if action:
                    self.action_queue.put(action)
            elif msg.message == WM_RELOAD_HOTKEYS:
                self._register_all(user32)

        for hk_id in list(self._id_to_action.keys()):
            user32.UnregisterHotKey(None, hk_id)
        self._id_to_action.clear()


class TkTooltip:
    """Non-activating dark tooltip for floating bar controls."""

    def __init__(self, widget: tk.Widget, text_or_fn: str | Any):
        self.widget = widget
        self.text_or_fn = text_or_fn
        self._job: str | None = None
        self._win: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress-1>", self._hide, add="+")

    def _schedule(self, _evt: tk.Event | None = None) -> None:
        self._cancel()
        self._job = self.widget.after(350, self._show)

    def _cancel(self) -> None:
        if self._job:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _show(self) -> None:
        self._job = None
        if self._win is not None:
            return
        text = self.text_or_fn() if callable(self.text_or_fn) else str(self.text_or_fn or "")
        if not text:
            return
        win = tk.Toplevel(self.widget)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#334155")
        lbl = tk.Label(
            win,
            text=text,
            bg="#0f172a",
            fg="#f1f5f9",
            font=("Microsoft YaHei UI", 8),
            padx=7,
            pady=4,
            justify=tk.LEFT,
        )
        lbl.pack(padx=1, pady=1)
        win.update_idletasks()
        tw = win.winfo_reqwidth()
        th = win.winfo_reqheight()
        sw = max(320, self.widget.winfo_screenwidth())
        wx = self.widget.winfo_rootx() + max(0, (self.widget.winfo_width() - tw) // 2)
        wx = max(4, min(wx, sw - tw - 4))
        wy = self.widget.winfo_rooty() - th - 6
        if wy < 4:
            wy = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        win.geometry(f"+{wx}+{wy}")
        if IS_WINDOWS:
            try:
                wid = win.winfo_id()
                parent = ctypes.windll.user32.GetParent(wid)
                apply_floating_window_styles(int(parent or wid))
            except Exception:
                pass
        self._win = win

    def _hide(self, _evt: tk.Event | None = None) -> None:
        self._cancel()
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None


class FloatingBarApp:
    BG = "#161a22"
    BG_BTN = "#222936"
    BG_HOVER = "#2d3748"
    BORDER = "#334155"
    FG = "#f1f5f9"
    FG_MUTED = "#94a3b8"
    ACCENT = "#2563eb"
    WARN = "#d97706"
    DANGER = "#dc2626"

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_mgr = ConfigManager(self.data_dir)
        self.cache = AudioCache(self.data_dir)
        self.failover = FailoverTracker(self.data_dir)
        self.store = Store()

        self.cfg = self.config_mgr.load()
        self._cfg_mtime = self._get_cfg_mtime()
        self.state_path = self.data_dir / "floating_bar_state.json"
        saved_ui = _read_json(self.state_path)
        self.collapsed = bool(saved_ui.get("collapsed", False))

        self.current_cid = str(_read_json(self.data_dir / "live_state.json").get("conversation_id", "")).strip()
        self.sessions_cache: list[dict[str, Any]] = []
        self._last_session_scan = 0.0
        self._refresh_sessions(force=True)
        if not self.current_cid and self.sessions_cache:
            self.current_cid = str(self.sessions_cache[0].get("id", ""))

        ctrl = self._read_global_control()
        self.volume = float(ctrl.get("volume", self.cfg.get("volume", 1.0)))
        self.muted = bool(ctrl.get("muted", self.cfg.get("muted", False)))
        self.global_paused = bool(ctrl.get("paused", False))
        self.last_stop_epoch = int(ctrl.get("stop_epoch", 0) or 0)

        self._play_lock = threading.Lock()
        self._play_token = 0
        self._is_playing = False
        self._is_loading = False
        self._pending_other: list[dict[str, Any]] = []
        self._is_dragging_vol = False
        self._last_local_vol_ts = 0.0
        self._last_live_push_ts = 0.0
        self._vol_save_job: str | None = None
        self._status_flash_until = 0.0
        self._status_flash_text = ""

        self.action_queue: queue.Queue[str] = queue.Queue()
        self.hotkey_thread = HotkeyListenerThread(self.action_queue, self.cfg.get("hotkeys", {}))
        self.hotkey_thread.start()

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.94)
        self.root.configure(bg=self.BORDER)

        self._drag_origin: tuple[int, int, int, int] | None = None
        self._drag_moved = False

        self._build_ui()
        self._apply_geometry(saved_ui.get("x"), saved_ui.get("y"))
        self.root.after(30, self._apply_win_styles)
        self.root.after(200, self._tick)

    def _get_cfg_mtime(self) -> float:
        try:
            return self.config_mgr.config_path.stat().st_mtime
        except OSError:
            return 0.0

    def _read_global_control(self) -> dict[str, Any]:
        ctrl_path = self.data_dir / "global_control.json"
        data = _read_json(ctrl_path)
        if not data:
            data = {
                "volume": float(self.cfg.get("volume", 1.0)),
                "muted": bool(self.cfg.get("muted", False)),
                "paused": False,
                "stop_epoch": 0,
                "updated_at": time.time(),
            }
            _atomic_write_json(ctrl_path, data)
        return data

    def _write_global_control(self, patch: dict[str, Any], bump_stop: bool = False) -> dict[str, Any]:
        data = self._read_global_control()
        data.update(patch)
        if bump_stop:
            data["stop_epoch"] = int(data.get("stop_epoch", 0) or 0) + 1
            data["paused"] = False
        data["updated_at"] = time.time()
        _atomic_write_json(self.data_dir / "global_control.json", data)
        return data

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
                "source": source,
                "conversation_id": conversation_id,
                "chars": len(cleaned),
                "preview": cleaned[:60],
            }
        )
        _atomic_write_json(hist_path, items[-10:])

    def _refresh_sessions(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_session_scan) < 12.0:
            return
        try:
            self.sessions_cache = self.store.scan(limit=25, include_children=False)
            self._last_session_scan = now
        except Exception:
            pass

    def _title_for_cid(self, cid: str) -> str:
        if not cid:
            return "未选择对话"
        for s in self.sessions_cache:
            if s.get("id") == cid:
                t = str(s.get("title") or cid).strip()
                return (t[:9] + "…") if len(t) > 10 else t
        self._refresh_sessions(force=True)
        for s in self.sessions_cache:
            if s.get("id") == cid:
                t = str(s.get("title") or cid).strip()
                return (t[:9] + "…") if len(t) > 10 else t
        return cid[:8]

    def _build_ui(self) -> None:
        self.outer = tk.Frame(self.root, bg=self.BG, bd=0, highlightthickness=1, highlightbackground=self.BORDER)
        self.outer.pack(fill=tk.BOTH, expand=True)

        # Expanded bar frame
        self.bar_frame = tk.Frame(self.outer, bg=self.BG, padx=6, pady=4)
        self.drag_lbl = tk.Label(
            self.bar_frame,
            text="⋮⋮",
            bg=self.BG,
            fg=self.FG_MUTED,
            font=("Segoe UI", 10, "bold"),
            cursor="fleur",
            padx=2,
        )
        self.drag_lbl.pack(side=tk.LEFT)
        self._bind_drag(self.drag_lbl, allow_click_expand=False)

        self.conv_btn = tk.Button(
            self.bar_frame,
            text="对话",
            command=self._show_conv_menu,
            bg=self.BG_BTN,
            fg=self.FG,
            activebackground=self.BG_HOVER,
            activeforeground=self.FG,
            relief=tk.FLAT,
            bd=0,
            padx=7,
            pady=2,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        )
        self.conv_btn.pack(side=tk.LEFT, padx=(3, 4))

        self.sel_btn = tk.Button(
            self.bar_frame,
            text="✨读选中",
            command=self._action_read_selection,
            bg=self.ACCENT,
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            padx=7,
            pady=2,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        )
        self.sel_btn.pack(side=tk.LEFT, padx=2)

        self.pause_btn = tk.Button(
            self.bar_frame,
            text="⏸",
            command=self._action_toggle_pause,
            bg=self.BG_BTN,
            fg=self.FG,
            activebackground=self.BG_HOVER,
            activeforeground=self.FG,
            relief=tk.FLAT,
            bd=0,
            width=3,
            pady=2,
            font=("Segoe UI Emoji", 9),
            cursor="hand2",
        )
        self.pause_btn.pack(side=tk.LEFT, padx=2)

        self.stop_btn = tk.Button(
            self.bar_frame,
            text="⏹",
            command=self._action_stop_all,
            bg="#3b1d23",
            fg="#fca5a5",
            activebackground="#7f1d1d",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            width=3,
            pady=2,
            font=("Segoe UI Emoji", 9),
            cursor="hand2",
        )
        self.stop_btn.pack(side=tk.LEFT, padx=2)

        self.auto_btn = tk.Button(
            self.bar_frame,
            text="🤖",
            command=self._action_toggle_auto_read,
            bg=self.BG_BTN,
            fg=self.FG_MUTED,
            activebackground=self.BG_HOVER,
            activeforeground=self.FG,
            relief=tk.FLAT,
            bd=0,
            width=3,
            pady=2,
            font=("Segoe UI Emoji", 9),
            cursor="hand2",
        )
        self.auto_btn.pack(side=tk.LEFT, padx=2)

        self.pending_btn = tk.Button(
            self.bar_frame,
            text="🔔1",
            command=self._action_read_next_pending,
            bg=self.WARN,
            fg="#ffffff",
            activebackground="#b45309",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            padx=5,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )

        self.mute_btn = tk.Button(
            self.bar_frame,
            text="🔊",
            command=self._action_toggle_mute,
            bg=self.BG,
            fg=self.FG,
            activebackground=self.BG_HOVER,
            activeforeground=self.FG,
            relief=tk.FLAT,
            bd=0,
            width=2,
            font=("Segoe UI Emoji", 9),
            cursor="hand2",
        )
        self.mute_btn.pack(side=tk.LEFT, padx=(4, 0))

        self.vol_canvas = tk.Canvas(
            self.bar_frame,
            width=78,
            height=22,
            bg=self.BG,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.vol_canvas.pack(side=tk.LEFT, padx=(1, 2))
        self.vol_canvas.bind("<ButtonPress-1>", self._on_vol_press)
        self.vol_canvas.bind("<B1-Motion>", self._on_vol_drag)
        self.vol_canvas.bind("<ButtonRelease-1>", self._on_vol_release)
        self.vol_canvas.bind("<MouseWheel>", self._on_vol_wheel)

        self.vol_pct_lbl = tk.Label(
            self.bar_frame,
            text="100%",
            width=4,
            anchor="e",
            bg=self.BG,
            fg=self.FG_MUTED,
            font=("Segoe UI", 8),
        )
        self.vol_pct_lbl.pack(side=tk.LEFT, padx=(0, 3))
        self.vol_pct_lbl.bind("<MouseWheel>", self._on_vol_wheel)

        self.collapse_btn = tk.Button(
            self.bar_frame,
            text="−",
            command=lambda: self._set_collapsed(True),
            bg=self.BG,
            fg=self.FG_MUTED,
            activebackground=self.BG_HOVER,
            activeforeground=self.FG,
            relief=tk.FLAT,
            bd=0,
            width=2,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )
        self.collapse_btn.pack(side=tk.LEFT, padx=1)

        self.close_btn = tk.Button(
            self.bar_frame,
            text="✕",
            command=self._quit,
            bg=self.BG,
            fg=self.FG_MUTED,
            activebackground=self.DANGER,
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            width=2,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.close_btn.pack(side=tk.LEFT, padx=1)

        # Collapsed Orb frame
        self.orb_frame = tk.Frame(self.outer, bg=self.BG)
        self.orb_canvas = tk.Canvas(
            self.orb_frame,
            width=40,
            height=40,
            bg=self.BG,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.orb_canvas.pack(fill=tk.BOTH, expand=True)
        self._bind_drag(self.orb_canvas, allow_click_expand=True)

        self._bind_hover(self.conv_btn, self.BG_BTN, self.BG_HOVER)
        self._bind_hover(self.collapse_btn, self.BG, self.BG_HOVER)
        self._bind_hover(self.mute_btn, self.BG, self.BG_HOVER)

        self._tooltips = [
            TkTooltip(self.drag_lbl, "按住拖动悬浮栏位置"),
            TkTooltip(self.conv_btn, lambda: f"当前对话：{self._full_title_for_cid(self.current_cid)}\n点击切换对话"),
            TkTooltip(
                self.sel_btn,
                lambda: f"划选任意文本后朗读 ({self._hk('read_selection', 'Alt+Right')})",
            ),
            TkTooltip(
                self.pause_btn,
                lambda: f"{'继续朗读' if self.global_paused else '全局暂停'} ({self._hk('toggle_pause', 'Alt+Left')})",
            ),
            TkTooltip(
                self.stop_btn,
                lambda: f"全局停止所有朗读 ({self._hk('stop_all', 'Alt+Down')})",
            ),
            TkTooltip(
                self.auto_btn,
                lambda: (
                    "本对话自动朗读：已开启（点击关闭）"
                    if self.current_cid in set(self.cfg.get("auto_read_conversation_ids") or [])
                    else "本对话自动朗读：已关闭（点击开启）"
                ),
            ),
            TkTooltip(
                self.pending_btn,
                lambda: "有未读完成的任务，点击立即补读：\n"
                + "\n".join(f"• {self._full_title_for_cid(str(x.get('conversation_id', '')))}" for x in self._pending_other[:4]),
            ),
            TkTooltip(self.mute_btn, lambda: "取消静音" if self.muted else "静音"),
            TkTooltip(self.vol_canvas, lambda: f"实时音量：{'静音' if self.muted else f'{int(round(self.volume * 100))}%'}（拖拽或滚轮调节）"),
            TkTooltip(self.collapse_btn, "收起为迷你圆球"),
            TkTooltip(self.close_btn, "关闭悬浮栏（可在 AGY 侧边栏重开）"),
            TkTooltip(
                self.orb_canvas,
                lambda: f"点击展开语音悬浮栏 | {self._full_title_for_cid(self.current_cid)}"
                + (f" | {len(self._pending_other)} 条待读" if self._pending_other else ""),
            ),
        ]

        self._render_mode()
        self._refresh_ui_state()

    def _hk(self, key: str, fallback: str) -> str:
        val = str((self.cfg.get("hotkeys") or {}).get(key) or fallback)
        return val.replace("Right", "→").replace("Left", "←").replace("Down", "↓").replace("Up", "↑")

    def _full_title_for_cid(self, cid: str) -> str:
        if not cid:
            return "未选择对话"
        for s in self.sessions_cache:
            if s.get("id") == cid:
                return str(s.get("title") or cid).strip()[:40]
        return cid[:12]

    def _bind_hover(self, btn: tk.Button, normal_bg: str, hover_bg: str) -> None:
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg), add="+")
        btn.bind("<Leave>", lambda _e: btn.configure(bg=normal_bg), add="+")

    def _bind_drag(self, widget: tk.Widget, allow_click_expand: bool) -> None:
        def on_press(evt: tk.Event) -> None:
            self._drag_origin = (evt.x_root, evt.y_root, self.root.winfo_x(), self.root.winfo_y())
            self._drag_moved = False

        def on_motion(evt: tk.Event) -> None:
            if not self._drag_origin:
                return
            sx, sy, wx, wy = self._drag_origin
            dx = evt.x_root - sx
            dy = evt.y_root - sy
            if abs(dx) > 4 or abs(dy) > 4:
                self._drag_moved = True
            nx, ny = self._clamp_xy(wx + dx, wy + dy)
            self.root.geometry(f"+{nx}+{ny}")

        def on_release(_evt: tk.Event) -> None:
            if self._drag_moved:
                self._save_ui_state()
            elif allow_click_expand and self.collapsed:
                self._set_collapsed(False)
            self._drag_origin = None

        widget.bind("<ButtonPress-1>", on_press)
        widget.bind("<B1-Motion>", on_motion)
        widget.bind("<ButtonRelease-1>", on_release)

    def _clamp_xy(self, x: int, y: int) -> tuple[int, int]:
        sw = max(300, self.root.winfo_screenwidth())
        sh = max(200, self.root.winfo_screenheight())
        w = 42 if self.collapsed else max(420, self.root.winfo_reqwidth())
        h = 42 if self.collapsed else max(38, self.root.winfo_reqheight())
        cx = max(0, min(int(x), sw - w))
        cy = max(0, min(int(y), sh - h))
        return cx, cy

    def _apply_geometry(self, x: Any, y: Any) -> None:
        self.root.update_idletasks()
        sw = max(640, self.root.winfo_screenwidth())
        sh = max(480, self.root.winfo_screenheight())
        default_x = sw - (56 if self.collapsed else 520)
        default_y = sh - 108
        rx = int(x) if isinstance(x, (int, float)) else default_x
        ry = int(y) if isinstance(y, (int, float)) else default_y
        cx, cy = self._clamp_xy(rx, ry)
        self.root.geometry(f"+{cx}+{cy}")

    def _save_ui_state(self) -> None:
        try:
            _atomic_write_json(
                self.state_path,
                {
                    "x": self.root.winfo_x(),
                    "y": self.root.winfo_y(),
                    "collapsed": self.collapsed,
                },
            )
        except Exception:
            pass

    def _apply_win_styles(self) -> None:
        if not IS_WINDOWS:
            return
        try:
            wid = self.root.winfo_id()
            parent = ctypes.windll.user32.GetParent(wid)
            hwnd = int(parent or wid)
            apply_floating_window_styles(hwnd)
        except Exception:
            pass

    def _render_mode(self) -> None:
        if self.collapsed:
            self.bar_frame.pack_forget()
            self.orb_frame.pack(fill=tk.BOTH, expand=True)
            self._draw_orb()
        else:
            self.orb_frame.pack_forget()
            self.bar_frame.pack(fill=tk.BOTH, expand=True)
        self.root.update_idletasks()
        cx, cy = self._clamp_xy(self.root.winfo_x(), self.root.winfo_y())
        self.root.geometry(f"+{cx}+{cy}")
        self.root.after(20, self._apply_win_styles)

    def _set_collapsed(self, val: bool) -> None:
        self.collapsed = val
        self._render_mode()
        self._save_ui_state()

    def _draw_orb(self) -> None:
        c = self.orb_canvas
        c.delete("all")
        ring = self.ACCENT if (self._is_playing or self._is_loading) else (self.WARN if self.global_paused else self.BORDER)
        c.create_oval(3, 3, 37, 37, fill=self.BG_BTN, outline=ring, width=2)
        icon = "⏸" if self.global_paused else ("🎵" if (self._is_playing or self._is_loading) else ("🔇" if self.muted else "🔊"))
        c.create_text(20, 20, text=icon, fill=self.FG, font=("Segoe UI Emoji", 12))
        if self._pending_other:
            c.create_oval(27, 3, 37, 13, fill=self.WARN, outline=self.BG, width=1)

    def _flash(self, text: str, sec: float = 2.5) -> None:
        self._status_flash_text = text
        self._status_flash_until = time.time() + sec
        self._refresh_ui_state()

    def _refresh_ui_state(self) -> None:
        now = time.time()
        if now < self._status_flash_until and self._status_flash_text:
            label = self._status_flash_text
        else:
            prefix = "🎵 " if self._is_playing else ("⏳ " if self._is_loading else "")
            label = prefix + self._title_for_cid(self.current_cid)
        self.conv_btn.configure(text=label)

        auto_ids = set(self.cfg.get("auto_read_conversation_ids") or [])
        auto_on = bool(self.current_cid and self.current_cid in auto_ids)
        self.auto_btn.configure(
            bg=self.ACCENT if auto_on else self.BG_BTN,
            fg="#ffffff" if auto_on else self.FG_MUTED,
        )

        if self.global_paused:
            self.pause_btn.configure(text="▶", bg=self.WARN, fg="#ffffff")
        else:
            self.pause_btn.configure(text="⏸", bg=self.BG_BTN, fg=self.FG)

        self.mute_btn.configure(text="🔇" if (self.muted or self.volume <= 0.0) else "🔊")
        self._draw_volume_slider()

        if self._pending_other:
            self.pending_btn.configure(text=f"🔔{len(self._pending_other)}")
            if not self.pending_btn.winfo_manager():
                self.pending_btn.pack(side=tk.LEFT, padx=2, before=self.mute_btn)
        else:
            if self.pending_btn.winfo_manager():
                self.pending_btn.pack_forget()

        if self.collapsed:
            self._draw_orb()

    def _show_conv_menu(self) -> None:
        self._refresh_sessions(force=True)
        pending_cids = {p.get("conversation_id") for p in list_valid_pending_triggers(self.data_dir)}
        menu = tk.Menu(self.root, tearoff=0, bg=self.BG, fg=self.FG, activebackground=self.ACCENT, activeforeground="#ffffff")
        for s in self.sessions_cache[:15]:
            cid = str(s.get("id", ""))
            title = str(s.get("title") or cid)[:26]
            mark = "🔔 " if cid in pending_cids else ("✓ " if cid == self.current_cid else "   ")
            menu.add_command(label=f"{mark}{title}", command=lambda c=cid: self._switch_conversation(c, read_pending=True))
        if not self.sessions_cache:
            menu.add_command(label="暂无本地对话记录", state=tk.DISABLED)
        x = self.conv_btn.winfo_rootx()
        y = max(0, self.conv_btn.winfo_rooty() - 8)
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _write_playback_state(
        self,
        active: bool,
        cid: str = "",
        source: str = "",
        chunk_text: str = "",
        chunk_index: int = 0,
        chunk_count: int = 0,
    ) -> None:
        try:
            _atomic_write_json(
                self.data_dir / "playback_state.json",
                {
                    "active": bool(active),
                    "conversation_id": cid,
                    "source": source,
                    "chunk_text": chunk_text,
                    "chunk_index": chunk_index,
                    "chunk_count": chunk_count,
                    "updated_at": time.time(),
                },
            )
        except Exception:
            pass

    def _stop_local_audio(self) -> None:
        with self._play_lock:
            self._play_token += 1
            self._is_playing = False
            self._is_loading = False
        self._write_playback_state(False)
        self._refresh_ui_state()

    def _switch_conversation(self, cid: str, read_pending: bool = True) -> None:
        cid = (cid or "").strip()
        if not cid:
            return
        if cid != self.current_cid:
            self._stop_local_audio()
            self.current_cid = cid
        if read_pending:
            trig_path = self.data_dir / "pending_triggers" / f"{cid}.json"
            trig = atomic_claim_trigger(trig_path)
            if trig and trig.get("text"):
                self._start_reading(str(trig["text"]), "待读补读", cid)
                return
        self._refresh_ui_state()

    def _start_reading(self, raw_text: str, source: str, cid: str) -> None:
        self.cfg = self.config_mgr.load()
        if not is_any_profile_configured(self.cfg):
            self._flash("未配置TTS密钥")
            return
        cleaned = clean_for_speech(
            raw_text,
            skip_code=bool(self.cfg.get("skip_code", True)),
            strip_markdown=bool(self.cfg.get("strip_markdown", True)),
            strip_thinking=bool(self.cfg.get("strip_thinking", True)),
        )
        chunks = split_text_chunks(cleaned, max_chars=int(self.cfg.get("chunk_size", 350) or 350))
        if not chunks:
            self._flash("无可朗读正文")
            return

        stop_background_player(self.data_dir)
        ctrl = self._write_global_control({}, bump_stop=True)
        claimed_epoch = int(ctrl.get("stop_epoch", 0) or 0)
        self.last_stop_epoch = claimed_epoch
        self.global_paused = False
        self._record_play_history(source, cid, cleaned)

        with self._play_lock:
            self._play_token += 1
            token = self._play_token
            self._is_loading = True
            self._is_playing = False
        self._refresh_ui_state()

        threading.Thread(
            target=self._playback_worker,
            args=(token, claimed_epoch, chunks, dict(self.cfg), cid, source),
            daemon=True,
        ).start()

    def _playback_worker(
        self,
        token: int,
        claimed_epoch: int,
        chunks: list[str],
        cfg: dict[str, Any],
        cid: str,
        source: str,
    ) -> None:
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        futures: dict[int, concurrent.futures.Future[dict[str, Any]]] = {}

        def submit_chunk(idx: int) -> concurrent.futures.Future[dict[str, Any]]:
            if idx not in futures:
                futures[idx] = executor.submit(
                    synthesize_with_failover,
                    chunks[idx],
                    cfg,
                    self.cache,
                    self.failover,
                )
            return futures[idx]

        def ctrl_reader() -> dict[str, Any]:
            with self._play_lock:
                if token != self._play_token:
                    return {"stop_epoch": claimed_epoch + 999999}
            return self._read_global_control()

        try:
            for idx in range(len(chunks)):
                with self._play_lock:
                    if token != self._play_token:
                        return
                if idx + 1 < len(chunks):
                    submit_chunk(idx + 1)

                res = submit_chunk(idx).result()
                with self._play_lock:
                    if token != self._play_token:
                        return
                    self._is_loading = False
                    self._is_playing = True
                self._write_playback_state(
                    True,
                    cid=cid,
                    source=source,
                    chunk_text=chunks[idx],
                    chunk_index=idx,
                    chunk_count=len(chunks),
                )
                self.root.after(0, self._refresh_ui_state)

                audio_bytes = base64.b64decode(res["audio_base64"])
                ext = ".wav" if "wav" in res.get("mime_type", "") else ".mp3"
                tmp_audio = self.data_dir / f"bar_audio_{os.getpid()}_{idx}{ext}"
                tmp_audio.write_bytes(audio_bytes)
                try:
                    completed = play_audio_file_controlled(
                        tmp_audio,
                        ctrl_reader,
                        initial_stop_epoch=claimed_epoch,
                    )
                finally:
                    try:
                        tmp_audio.unlink()
                    except OSError:
                        pass
                if not completed:
                    return
        except Exception:
            self.root.after(0, lambda: self._flash("合成失败"))
        finally:
            executor.shutdown(wait=False)
            with self._play_lock:
                is_owner = token == self._play_token
                if is_owner:
                    self._is_loading = False
                    self._is_playing = False
            if is_owner:
                self._write_playback_state(False)
            self.root.after(0, self._refresh_ui_state)

    def _action_read_selection(self) -> None:
        self._flash("获取选中...")

        def worker() -> None:
            txt = capture_selected_text()
            if not txt:
                self.root.after(0, lambda: self._flash("未检测到选中文本"))
                return
            self.root.after(0, lambda: self._start_reading(txt, "划选朗读", self.current_cid))

        threading.Thread(target=worker, daemon=True).start()

    def _action_toggle_pause(self) -> None:
        ctrl = self._read_global_control()
        next_paused = not bool(ctrl.get("paused", False))
        self._write_global_control({"paused": next_paused})
        self.global_paused = next_paused
        self._refresh_ui_state()

    def _action_stop_all(self) -> None:
        self._stop_local_audio()
        ctrl = self._write_global_control({"paused": False}, bump_stop=True)
        self.last_stop_epoch = int(ctrl.get("stop_epoch", 0) or 0)
        self.global_paused = False
        trig_dir = self.data_dir / "pending_triggers"
        if trig_dir.is_dir():
            for p in trig_dir.glob("*.json"):
                try:
                    p.unlink()
                except OSError:
                    pass
        stop_background_player(self.data_dir)
        self._pending_other = []
        self._flash("已全部停止", 1.5)

    def _action_toggle_auto_read(self) -> None:
        if not self.current_cid:
            return
        cfg = self.config_mgr.load()
        ids = [x for x in (cfg.get("auto_read_conversation_ids") or []) if x]
        if self.current_cid in ids:
            ids = [x for x in ids if x != self.current_cid]
            msg = "自动朗读:关"
        else:
            ids.append(self.current_cid)
            msg = "自动朗读:开"
        self.cfg = self.config_mgr.save({"auto_read_conversation_ids": ids})
        self._cfg_mtime = self._get_cfg_mtime()
        self._flash(msg, 1.5)

    def _action_read_next_pending(self) -> None:
        if not self._pending_other:
            return
        nxt = self._pending_other[0]
        cid = str(nxt.get("conversation_id", ""))
        if cid:
            self._switch_conversation(cid, read_pending=True)

    def _draw_volume_slider(self) -> None:
        c = self.vol_canvas
        c.delete("all")
        w, h = 78, 22
        pad = 6
        cy = h // 2
        usable = w - pad * 2
        val = 0.0 if self.muted else max(0.0, min(1.0, self.volume))
        knob_x = pad + val * usable
        fill_col = "#64748b" if self.muted else "#3b82f6"
        c.create_line(pad, cy, w - pad, cy, fill="#2b3344", width=4, capstyle=tk.ROUND)
        if knob_x > pad:
            c.create_line(pad, cy, knob_x, cy, fill=fill_col, width=4, capstyle=tk.ROUND)
        c.create_oval(knob_x - 5, cy - 5, knob_x + 5, cy + 5, fill="#f8fafc", outline=fill_col, width=1.5)
        self.vol_pct_lbl.configure(text="静音" if (self.muted or self.volume <= 0.0) else f"{int(round(self.volume * 100))}%")

    def _set_vol_from_x(self, x: float) -> None:
        pad = 6.0
        usable = 78.0 - pad * 2.0
        self.volume = max(0.0, min(1.0, (x - pad) / usable))
        if self.volume > 0.0 and self.muted:
            self.muted = False
        self._last_local_vol_ts = time.time()
        self.mute_btn.configure(text="🔇" if (self.muted or self.volume <= 0.0) else "🔊")
        self._draw_volume_slider()
        self._push_vol_live()
        self._schedule_vol_save()

    def _on_vol_press(self, evt: tk.Event) -> None:
        self._is_dragging_vol = True
        self._set_vol_from_x(float(evt.x))

    def _on_vol_drag(self, evt: tk.Event) -> None:
        self._set_vol_from_x(float(evt.x))

    def _on_vol_release(self, evt: tk.Event) -> None:
        self._set_vol_from_x(float(evt.x))
        self._is_dragging_vol = False
        self._commit_vol_save_now()

    def _on_vol_wheel(self, evt: tk.Event) -> None:
        delta = 0.05 if getattr(evt, "delta", 0) > 0 else -0.05
        self.volume = max(0.0, min(1.0, self.volume + delta))
        if self.volume > 0.0 and self.muted:
            self.muted = False
        self._last_local_vol_ts = time.time()
        self.mute_btn.configure(text="🔇" if (self.muted or self.volume <= 0.0) else "🔊")
        self._draw_volume_slider()
        self._push_vol_live(force=True)
        self._schedule_vol_save()

    def _action_toggle_mute(self) -> None:
        self.muted = not self.muted
        self._last_local_vol_ts = time.time()
        self._push_vol_live(force=True)
        self._schedule_vol_save()
        self._refresh_ui_state()

    def _push_vol_live(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_live_push_ts) < 0.05:
            return
        self._last_live_push_ts = now
        self._write_global_control({"volume": self.volume, "muted": self.muted})

    def _schedule_vol_save(self) -> None:
        if self._vol_save_job:
            self.root.after_cancel(self._vol_save_job)
        self._vol_save_job = self.root.after(180, self._commit_vol_save_now)

    def _commit_vol_save_now(self) -> None:
        if self._vol_save_job:
            try:
                self.root.after_cancel(self._vol_save_job)
            except Exception:
                pass
            self._vol_save_job = None
        self._write_global_control({"volume": self.volume, "muted": self.muted})
        self.cfg = self.config_mgr.save({"volume": self.volume, "muted": self.muted})
        self._cfg_mtime = self._get_cfg_mtime()

    def _panel_visible_for(self, cid: str, now: float) -> bool:
        hb = _read_json(self.data_dir / "panel_heartbeats.json")
        entry = hb.get(cid)
        if not isinstance(entry, dict):
            return False
        vis = bool(entry.get("visible", True))
        ts = float(entry.get("ts", 0) or 0)
        return vis and (now - ts) <= 3.5

    def _tick(self) -> None:
        now = time.time()
        try:
            while True:
                act = self.action_queue.get_nowait()
                if act == "read_selection":
                    self._action_read_selection()
                elif act == "toggle_pause":
                    self._action_toggle_pause()
                elif act == "stop_all":
                    self._action_stop_all()
        except queue.Empty:
            pass

        mtime = self._get_cfg_mtime()
        if mtime != self._cfg_mtime:
            self._cfg_mtime = mtime
            self.cfg = self.config_mgr.load()
            self.hotkey_thread.update_hotkeys(self.cfg.get("hotkeys", {}))

        ctrl = self._read_global_control()
        ctrl_epoch = int(ctrl.get("stop_epoch", 0) or 0)
        if ctrl_epoch > self.last_stop_epoch:
            self.last_stop_epoch = ctrl_epoch
            self._stop_local_audio()
        self.global_paused = bool(ctrl.get("paused", False))
        if not self._is_dragging_vol and not self._vol_save_job and (now - self._last_local_vol_ts) >= 0.4:
            self.volume = float(ctrl.get("volume", self.volume))
            self.muted = bool(ctrl.get("muted", self.muted))

        # Sync active conversation: any visible web panel always takes precedence over live_state.json
        live = _read_json(self.data_dir / "live_state.json")
        live_cid = str(live.get("conversation_id", "")).strip()
        hb = _read_json(self.data_dir / "panel_heartbeats.json")
        best_vis_cid = ""
        best_vis_ts = -1.0
        for k, v in hb.items():
            if not isinstance(v, dict):
                continue
            if v.get("visible", True) and (now - float(v.get("ts", 0) or 0)) <= 6.0:
                f_ts = float(v.get("focused_at", 0) or 0)
                if f_ts > best_vis_ts:
                    best_vis_ts = f_ts
                    best_vis_cid = k
        best_cid = best_vis_cid or live_cid

        if best_cid and best_cid != self.current_cid:
            self._stop_local_audio()
            self.current_cid = best_cid

        # Scheme A: Floating bar never auto-plays pending triggers; it only shows bell alerts for manual playback
        pending = list_valid_pending_triggers(self.data_dir, now)
        self._pending_other = [
            item for item in pending if not self._panel_visible_for(str(item.get("conversation_id", "")), now)
        ]

        self._refresh_ui_state()
        self.root.after(350, self._tick)

    def _quit(self) -> None:
        self._stop_local_audio()
        self._save_ui_state()
        self.hotkey_thread.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description="AGY Voice Reader Floating Bar")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path.home() / ".gemini/antigravity/plugin_data/voice-reader",
    )
    args = parser.parse_args()
    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    mutex = acquire_single_instance_mutex("Local\\AGYVoiceReaderFloatingBar")
    if mutex is None:
        return

    pid_file = data_dir / "floating_bar.pid"
    my_pid = str(os.getpid())
    pid_file.write_text(my_pid, encoding="utf-8")
    try:
        app = FloatingBarApp(data_dir)
        app.run()
    finally:
        try:
            if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == my_pid:
                pid_file.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
