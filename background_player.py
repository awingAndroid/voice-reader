"""Detached background audio player with live global volume/pause/stop support."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from transcript_store import clean_for_speech, split_text_chunks  # noqa: E402
from tts_providers import AudioCache, ConfigManager, FailoverTracker, synthesize_with_failover  # noqa: E402
from win_helpers import play_audio_file_controlled  # noqa: E402


def _read_global_control(data_dir: Path) -> dict[str, Any]:
    path = data_dir / "global_control.json"
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def run_player(data_dir: Path) -> None:
    data_dir = Path(data_dir)
    pid_file = data_dir / "bg_player.pid"
    task_file = data_dir / "bg_task.json"
    my_pid = str(os.getpid())
    pid_file.write_text(my_pid, encoding="utf-8")
    temp_files: list[Path] = []
    try:
        if not task_file.is_file():
            return
        task = json.loads(task_file.read_text(encoding="utf-8"))
        raw_text = str(task.get("text", "")).strip()
        if not raw_text:
            return

        cfg = ConfigManager(data_dir).load()
        cleaned = clean_for_speech(
            raw_text,
            skip_code=bool(cfg.get("skip_code", True)),
            strip_markdown=bool(cfg.get("strip_markdown", True)),
            strip_thinking=bool(cfg.get("strip_thinking", True)),
        )
        chunks = split_text_chunks(cleaned, max_chars=int(cfg.get("chunk_size", 350) or 350))
        if not chunks:
            return

        init_ctrl = _read_global_control(data_dir)
        initial_stop_epoch = int(init_ctrl.get("stop_epoch", 0) or 0)

        cache = AudioCache(data_dir)
        failover = FailoverTracker(data_dir)
        for idx, chunk in enumerate(chunks):
            cur_ctrl = _read_global_control(data_dir)
            if int(cur_ctrl.get("stop_epoch", 0) or 0) > initial_stop_epoch:
                break

            res = synthesize_with_failover(
                text=chunk,
                cfg=cfg,
                cache=cache,
                failover_tracker=failover,
            )
            audio_bytes = base64.b64decode(res["audio_base64"])
            ext = ".wav" if "wav" in res.get("mime_type", "") else ".mp3"
            tmp_audio = data_dir / f"bg_audio_{os.getpid()}_{idx}{ext}"
            tmp_audio.write_bytes(audio_bytes)
            temp_files.append(tmp_audio)
            completed = play_audio_file_controlled(
                tmp_audio,
                lambda: _read_global_control(data_dir),
                initial_stop_epoch=initial_stop_epoch,
            )
            try:
                tmp_audio.unlink()
            except OSError:
                pass
            if not completed:
                break
    except Exception:
        pass
    finally:
        for f in temp_files:
            try:
                if f.exists():
                    f.unlink()
            except OSError:
                pass
        try:
            if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == my_pid:
                pid_file.unlink()
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Background audio playback worker")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path.home() / ".gemini/antigravity/plugin_data/voice-reader",
    )
    args = parser.parse_args()
    run_player(args.data_dir)


if __name__ == "__main__":
    main()
