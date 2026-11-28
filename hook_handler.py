"""AGY lifecycle hook handler with per-conversation isolation & thinking filtering."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from transcript_store import (  # noqa: E402
    Store,
    clean_for_speech,
    clean_newlines,
    is_child_conversation,
)
from tts_providers import ConfigManager, is_any_profile_configured  # noqa: E402
from win_helpers import (  # noqa: E402
    is_floating_bar_running,
    launch_floating_bar,
    stop_background_player,
)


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


def _transcript_candidates(transcript_path: str, cid: str) -> list[Path]:
    candidates: list[Path] = []
    if transcript_path:
        tp = Path(transcript_path)
        if tp.name == "transcript.jsonl":
            candidates.append(tp.with_name("transcript_full.jsonl"))
        candidates.append(tp)
    if cid:
        for app_dir in (Path.home() / ".gemini/antigravity", Path.home() / ".gemini/antigravity-ide"):
            log_dir = app_dir / "brain" / cid / ".system_generated/logs"
            candidates.append(log_dir / "transcript_full.jsonl")
            candidates.append(log_dir / "transcript.jsonl")
    return candidates


def _count_user_inputs(transcript_path: str, cid: str) -> int:
    """Count USER_INPUT turns in a conversation transcript to distinguish new prompts from background loops."""
    for path in _transcript_candidates(transcript_path, cid):
        if not path.is_file():
            continue
        try:
            raw = path.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError:
            continue
        count = 0
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("type") == "USER_INPUT":
                count += 1
        return count
    return 0


def _extract_latest_reply(transcript_path: str, cid: str) -> tuple[str, Any]:
    """Return only the final reply after the last USER_INPUT, excluding tool steps & thinking."""
    candidates = _transcript_candidates(transcript_path, cid)

    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = path.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError:
            continue

        rows: list[dict[str, Any]] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                if isinstance(row, dict):
                    rows.append(row)
            except ValueError:
                continue

        last_user_idx = -1
        for i, row in enumerate(rows):
            if row.get("type") == "USER_INPUT":
                last_user_idx = i

        latest_text = ""
        latest_step: Any = "?"
        for row in rows[last_user_idx + 1 :]:
            if (
                row.get("type") in {"PLANNER_RESPONSE", "ASSISTANT", "ASSISTANT_MESSAGE"}
                and row.get("content")
                and not row.get("tool_calls")
            ):
                body = clean_newlines(str(row["content"])).strip()
                if body:
                    latest_text = body
                    latest_step = row.get("step_index", "?")
        if latest_text:
            return latest_text, latest_step

    if cid:
        store = Store()
        for tag in ("app", "ide"):
            try:
                res = store.get_messages(f"{tag}:{cid}", max_messages=30)
                msgs = res.get("messages", [])
                if msgs and msgs[-1].get("role") == "assistant" and msgs[-1].get("content"):
                    return str(msgs[-1]["content"]), msgs[-1].get("step", "?")
            except Exception:
                continue
    return "", "?"


def _bump_stop_epoch(data_dir: Path) -> None:
    ctrl_path = data_dir / "global_control.json"
    ctrl = _read_json(ctrl_path)
    if not ctrl:
        cfg = ConfigManager(data_dir).load()
        ctrl = {
            "volume": float(cfg.get("volume", 1.0) if cfg.get("volume") is not None else 1.0),
            "muted": bool(cfg.get("muted", False)),
            "paused": False,
            "stop_epoch": 0,
        }
    ctrl["stop_epoch"] = int(ctrl.get("stop_epoch", 0) or 0) + 1
    ctrl["paused"] = False
    ctrl["updated_at"] = time.time()
    _atomic_write_json(ctrl_path, ctrl)


def _handle(payload: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    event = str(payload.get("hookEventName", ""))
    cid = str(payload.get("conversationId", "")).strip()
    tpath = str(payload.get("transcriptPath", "")).strip()

    if event == "SessionStart":
        cfg = ConfigManager(data_dir).load()
        if cfg.get("floating_bar_autostart", True) and not is_floating_bar_running(data_dir):
            launch_floating_bar(HERE, data_dir)
        return {}

    # Subagent / child conversations never hijack live focus or trigger auto-read
    if not cid or is_child_conversation(cid):
        return {"decision": ""} if event == "Stop" else {}

    if event == "PreInvocation":
        counts_path = data_dir / "user_input_counts.json"
        user_counts = _read_json(counts_path)
        prev_uc = int(user_counts.get(cid, 0) or 0) if cid in user_counts else -1
        curr_uc = _count_user_inputs(tpath, cid)
        # Only a new USER_INPUT (or first ever turn of a brand-new conversation) represents user focus;
        # background agent/tool iterations must NOT hijack live_state or interrupt another conversation's audio.
        has_new_user_input = (curr_uc > max(0, prev_uc)) or (prev_uc < 0 and curr_uc == 0)
        if not has_new_user_input:
            return {}

        user_counts[cid] = curr_uc
        if len(user_counts) > 100:
            user_counts = dict(list(user_counts.items())[-100:])
        _atomic_write_json(counts_path, user_counts)

        prev_live = _read_json(data_dir / "live_state.json")
        prev_cid = str(prev_live.get("conversation_id", "")).strip()
        if prev_cid and prev_cid != cid:
            _bump_stop_epoch(data_dir)
            stop_background_player(data_dir)
        _atomic_write_json(
            data_dir / "live_state.json",
            {
                "conversation_id": cid,
                "transcript_path": tpath,
                "event": event,
                "updated_at": time.time(),
            },
        )
        return {}

    if event == "Stop" and str(payload.get("terminationReason", "")) == "NO_TOOL_CALL":
        cfg = ConfigManager(data_dir).load()
        enabled_cids = set(cfg.get("auto_read_conversation_ids") or [])
        if cid not in enabled_cids or not is_any_profile_configured(cfg):
            return {"decision": ""}

        text, step = _extract_latest_reply(tpath, cid)
        cleaned = clean_for_speech(
            text,
            skip_code=bool(cfg.get("skip_code", True)),
            strip_markdown=bool(cfg.get("strip_markdown", True)),
            strip_thinking=bool(cfg.get("strip_thinking", True)),
        )
        if not cleaned:
            return {"decision": ""}

        digest = hashlib.sha256(f"{cid}:{step}:{text}".encode("utf-8")).hexdigest()[:24]
        last_map = _read_json(data_dir / "last_auto_read.json")
        if not isinstance(last_map.get(cid), dict):
            last_map = {k: v for k, v in last_map.items() if isinstance(v, dict)}
        if last_map.get(cid, {}).get("digest") == digest:
            return {"decision": ""}

        last_map[cid] = {"digest": digest, "updated_at": time.time()}
        if len(last_map) > 50:
            sorted_keys = sorted(
                last_map.keys(),
                key=lambda k: float(last_map[k].get("updated_at", 0) or 0),
                reverse=True,
            )[:50]
            last_map = {k: last_map[k] for k in sorted_keys}
        _atomic_write_json(data_dir / "last_auto_read.json", last_map)

        # Always persist ONLY the latest completed reply for this conversation so switching back reads it
        _atomic_write_json(
            data_dir / "pending_triggers" / f"{cid}.json",
            {
                "trigger_id": str(uuid.uuid4()),
                "conversation_id": cid,
                "step": step,
                "text": text,
                "preview": cleaned[:80],
                "created_at": time.time(),
            },
        )

        heartbeats = _read_json(data_dir / "panel_heartbeats.json")
        hb_entry = heartbeats.get(cid)
        hb_ts = float(hb_entry.get("ts", 0) or 0) if isinstance(hb_entry, dict) else 0.0
        hb_vis = bool(hb_entry.get("visible", True)) if isinstance(hb_entry, dict) else False
        panel_open_for_conv = hb_vis and (time.time() - hb_ts) <= 6.0
        bar_running = is_floating_bar_running(data_dir)

        if not panel_open_for_conv and not bar_running and cfg.get("background_auto_read", False):
            stop_background_player(data_dir)
            _atomic_write_json(
                data_dir / "bg_task.json",
                {
                    "text": text,
                    "conversation_id": cid,
                    "step": step,
                    "created_at": time.time(),
                },
            )
            flags = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            subprocess.Popen(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(HERE / "background_player.py"),
                    "--data-dir",
                    str(data_dir),
                ],
                creationflags=flags,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        return {"decision": ""}

    if event == "Stop":
        return {"decision": ""}
    return {}


def main() -> None:
    data_dir = Path(
        os.environ.get("PLUGIN_DATA", "").strip()
        or str(Path.home() / ".gemini/antigravity/plugin_data/voice-reader")
    )
    out: dict[str, Any] = {}
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict):
            out = _handle(payload, data_dir)
    except Exception:
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    if sys.stdin:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
