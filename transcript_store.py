"""Read-only Antigravity transcript reader, thinking filter, document loader, and speech chunker.

Pure Python standard library only.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
MAX_MESSAGE_CHARS = 60_000
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_DIR_ITEMS = 200

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".org", ".adoc",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".csv", ".tsv", ".log",
    ".html", ".htm", ".xml", ".svg",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs",
    ".css", ".scss", ".sql", ".sh", ".ps1", ".bat", ".cmd",
    ".java", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache"}

# Thinking-process stripping patterns
THINK_TAG_BLOCK_RE = re.compile(
    r"<(?:think|thinking|thought|reasoning|internal_thought)\b[^>]*>[\s\S]*?</(?:think|thinking|thought|reasoning|internal_thought)>",
    re.IGNORECASE,
)
ORPHAN_CLOSE_THINK_RE = re.compile(
    r"^[\s\S]*?</(?:think|thinking|thought|reasoning|internal_thought)>",
    re.IGNORECASE,
)
FENCED_THINK_RE = re.compile(
    r"```(?:think|thinking|thought|reasoning)\b[^\n]*\n[\s\S]*?```",
    re.IGNORECASE,
)
BLOCKQUOTE_THINK_RE = re.compile(
    r"(?:^|\n)(?:>\s*(?:Thought\s+for|Thinking|思考过程|思考了|思考用时|推理过程)[^\n]*(?:\n>[^\n]*)*)",
    re.IGNORECASE,
)
OVERLAY_THOUGHT_BLOCK_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:Thought\s+for\s+[<\d.]+\s*(?:ms|s|sec|seconds|m|min)\b[^\n]*|思考(?:了|用时)\s*[<\d.]+\s*(?:毫秒|秒|分)[^\n]*)"
    r"[\s\S]*?"
    r"\n[ \t]*(?:原文|收起原文|重新转译|机翻降级)(?:\s*[·|]\s*[^\n]*)?[ \t]*(?=\n|$)",
    re.IGNORECASE,
)
CHROME_LINE_RE = re.compile(
    r"^[ \t]*(?:Thought\s+for\s+[<\d.]+\s*(?:ms|s|sec|seconds|m|min)\b.*|思考(?:了|用时)\s*[<\d.]+\s*(?:毫秒|秒|分).*|原文|收起原文|重新转译|机翻降级)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

FENCE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
RAW_URL_RE = re.compile(r"(?:https?|file)://[^\s<>()\"'`]+")
HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>\n]*>")
TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$", re.MULTILINE)
HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$", re.MULTILINE)
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
QUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+", re.MULTILINE)
EMPHASIS_RE = re.compile(r"(\*\*\*|\*\*|___|__|~~)")
SINGLE_STAR_RE = re.compile(r"(?<!\w)\*([^*\n]+)\*(?!\w)")


def clean_newlines(text: str) -> str:
    return text.replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "\n")


def strip_thinking_blocks(text: str) -> str:
    """Remove model thinking/reasoning blocks from transcripts or copied text."""
    out = clean_newlines(text)
    out = THINK_TAG_BLOCK_RE.sub("\n", out)
    if re.search(r"</(?:think|thinking|thought|reasoning|internal_thought)>", out, re.IGNORECASE):
        out = ORPHAN_CLOSE_THINK_RE.sub("\n", out)
    out = FENCED_THINK_RE.sub("\n", out)
    out = BLOCKQUOTE_THINK_RE.sub("\n", out)
    out = OVERLAY_THOUGHT_BLOCK_RE.sub("\n", out)
    out = CHROME_LINE_RE.sub("", out)
    return out.strip()


def extract_user_text(row: dict[str, Any]) -> str:
    text = clean_newlines(str(row.get("content", "")))
    match = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", text)
    body = match.group(1) if match else text
    body = re.sub(r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>", "", body)
    body = re.sub(r"<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>", "", body)
    return body.strip()


def iso_time(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


@contextmanager
def read_only_db(path: Path):
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    try:
        yield con
    finally:
        con.close()


def is_child_conversation(cid: str, roots: dict[str, Path] | None = None) -> bool:
    """Return True if conversation is a subagent/child conversation."""
    if not cid:
        return False
    check_roots = roots or {
        "app": Path.home() / ".gemini/antigravity",
        "ide": Path.home() / ".gemini/antigravity-ide",
    }
    for root in check_roots.values():
        db = root / "conversation_summaries.db"
        if not db.is_file():
            continue
        try:
            with read_only_db(db) as con:
                row = con.execute(
                    "SELECT parent_conversation_id, nesting_depth FROM conversation_summaries WHERE conversation_id=?",
                    (cid,),
                ).fetchone()
                if row:
                    parent = str(row["parent_conversation_id"] or "").strip()
                    depth = int(row["nesting_depth"] or 0)
                    if parent or depth > 0:
                        return True
        except sqlite3.Error:
            continue
    return False


@dataclass
class Session:
    key: str
    id: str
    root: Path
    label: str
    title: str
    modified: float
    logs: list[Path] = field(default_factory=list)
    status: str = ""
    step_count: int = 0
    index_available: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "id": self.id,
            "title": self.title,
            "source": self.label,
            "modified": iso_time(self.modified),
            "modified_ts": self.modified,
            "status": self.status,
            "step_count": self.step_count,
            "readable": bool(self.logs) or self.index_available,
        }


class Store:
    """Read-only scanner for local Antigravity conversations."""

    def __init__(self, roots: dict[str, Path] | None = None):
        self.roots = roots or {
            "app": Path.home() / ".gemini/antigravity",
            "ide": Path.home() / ".gemini/antigravity-ide",
        }
        self.sessions: dict[str, Session] = {}
        self.warnings: list[str] = []

    def scan(self, query: str = "", limit: int = 50, include_children: bool = False) -> list[dict[str, Any]]:
        sessions: dict[str, Session] = {}
        self.warnings = []
        for tag, root in self.roots.items():
            if not root.is_dir():
                continue
            label = {"app": "Antigravity App", "ide": "Antigravity IDE"}.get(tag, tag)
            metadata: dict[str, dict[str, Any]] = {}
            indexed: set[str] = set()
            db = root / "conversation_summaries.db"
            if db.exists():
                try:
                    with read_only_db(db) as con:
                        metadata = {
                            r["conversation_id"]: dict(r)
                            for r in con.execute(
                                "SELECT conversation_id,title,status,step_count,parent_conversation_id,nesting_depth "
                                "FROM conversation_summaries"
                            )
                        }
                        try:
                            indexed = {
                                r[0]
                                for r in con.execute(
                                    "SELECT DISTINCT conversation_id FROM conversations_fts"
                                )
                            }
                        except sqlite3.Error:
                            pass
                except sqlite3.Error as exc:
                    self.warnings.append(f"{label} 标题索引读取失败：{exc}")

            ids = set(metadata)
            for directory in (root / "brain", root / "conversations"):
                if directory.exists():
                    for p in directory.iterdir():
                        if (p.is_dir() or p.suffix in {".db", ".pb"}) and not p.is_symlink():
                            ids.add(p.name if p.is_dir() else p.stem)

            for cid in ids:
                if not ID_RE.fullmatch(cid):
                    continue
                meta = metadata.get(cid, {})
                if not include_children:
                    parent = str(meta.get("parent_conversation_id") or "").strip()
                    depth = int(meta.get("nesting_depth") or 0)
                    if parent or depth > 0:
                        continue

                brain = root / "brain" / cid
                logdir = brain / ".system_generated/logs"
                logs: list[Path] = []
                for fname in ("transcript_full.jsonl", "transcript.jsonl"):
                    p = logdir / fname
                    if p.is_file() and not p.is_symlink() and p.stat().st_size > 0:
                        logs = [p]
                        break
                if not logs:
                    for kind in ("transcript_full", "transcript"):
                        chunk_dir = logdir / "chunks" / kind
                        if chunk_dir.is_dir():
                            chunks = sorted(chunk_dir.glob("*.jsonl"))
                            if chunks:
                                logs = [p for p in chunks if not p.is_symlink()]
                                break
                data = root / "conversations" / (cid + ".db")
                old = root / "conversations" / (cid + ".pb")
                sources = logs or [p for p in (data, old, brain) if p.exists()]
                if not sources or (not logs and cid not in indexed):
                    continue

                title = str(meta.get("title", "")).strip()
                if not title and logs:
                    try:
                        with logs[0].open(encoding="utf-8-sig", errors="replace") as f:
                            for _, line in zip(range(25), f):
                                row = json.loads(line)
                                if row.get("type") == "USER_INPUT":
                                    lines = [
                                        s.strip(" #")
                                        for s in extract_user_text(row).splitlines()
                                        if s.strip() and not s.startswith("@[")
                                    ]
                                    title = (lines[0] if lines else "")[:100]
                                    break
                    except (OSError, ValueError):
                        pass

                key = f"{tag}:{cid}"
                sessions[key] = Session(
                    key=key,
                    id=cid,
                    root=root,
                    label=label,
                    title=title or cid,
                    modified=max(p.stat().st_mtime for p in sources),
                    logs=logs,
                    status=str(meta.get("status", "")),
                    step_count=int(meta.get("step_count", 0) or 0),
                    index_available=cid in indexed,
                )

        self.sessions = sessions
        ordered = sorted(sessions.values(), key=lambda s: s.modified, reverse=True)
        q = query.strip().lower()
        if q:
            ordered = [s for s in ordered if q in (s.title + " " + s.id).lower()]
        return [s.public() for s in ordered[: max(1, min(limit, 200))]]

    def get(self, key: str) -> Session:
        if key not in self.sessions:
            self.scan(limit=200)
        if key not in self.sessions:
            raise ValueError("未找到指定会话，请刷新列表后重试。")
        return self.sessions[key]

    def get_messages(self, key: str, max_messages: int = 200) -> dict[str, Any]:
        session = self.get(key)
        rows: list[dict[str, Any]] = []
        warnings: list[str] = []

        for path in session.logs:
            try:
                raw = path.read_bytes()
            except OSError as exc:
                warnings.append(f"无法读取 {path.name}：{exc}")
                continue
            for idx, line in enumerate(raw.decode("utf-8-sig", errors="replace").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        rows.append(row)
                except ValueError:
                    warnings.append(f"{path.name} 第 {idx} 行仍在写入或损坏，已跳过。")

        if not rows and session.index_available:
            try:
                with read_only_db(session.root / "conversation_summaries.db") as con:
                    for r in con.execute(
                        "SELECT chunk_index,user_body,agent_body FROM conversations_fts "
                        "WHERE conversation_id=? ORDER BY CAST(chunk_index AS INTEGER)",
                        (session.id,),
                    ):
                        for col, kind in (("user_body", "USER_INPUT"), ("agent_body", "PLANNER_RESPONSE")):
                            if r[col]:
                                rows.append(
                                    {
                                        "step_index": f"索引{r['chunk_index']}",
                                        "type": kind,
                                        "content": r[col],
                                        "created_at": "",
                                    }
                                )
                warnings.append("当前对话记录来自搜索索引摘要，可能与完整原文存在细微差异。")
            except sqlite3.Error as exc:
                warnings.append(f"搜索索引读取失败：{exc}")

        messages: list[dict[str, Any]] = []
        previous: tuple[str, str] | None = None
        for r in rows:
            kind = r.get("type", "")
            if kind == "USER_INPUT":
                role, role_label = "user", "用户"
                body = extract_user_text(r)
            elif kind in {"PLANNER_RESPONSE", "ASSISTANT", "ASSISTANT_MESSAGE"} and r.get("content") and not r.get("tool_calls"):
                role, role_label = "assistant", "AI"
                body = clean_newlines(str(r["content"])).strip()
            else:
                continue

            if not body:
                continue
            dedup_key = (role, body)
            if previous == dedup_key:
                continue
            previous = dedup_key

            truncated = len(body) > MAX_MESSAGE_CHARS
            content = body[:MAX_MESSAGE_CHARS] if truncated else body
            preview_text = re.sub(r"\s+", " ", content).strip()
            preview = preview_text[:140] + ("..." if len(preview_text) > 140 else "")
            messages.append(
                {
                    "index": len(messages),
                    "role": role,
                    "role_label": role_label,
                    "content": content,
                    "preview": preview,
                    "step": r.get("step_index", "?"),
                    "time": r.get("created_at", ""),
                    "char_count": len(body),
                    "truncated": truncated,
                }
            )

        if len(messages) > max_messages:
            messages = messages[-max_messages:]
            for idx, m in enumerate(messages):
                m["index"] = idx
            warnings.append(f"仅展示最近 {max_messages} 条对话消息。")

        return {
            "session": session.public(),
            "messages": messages,
            "warnings": warnings,
        }


def get_quick_roots(extra_dirs: list[str] | None = None) -> list[dict[str, str]]:
    candidates: list[tuple[str, Path]] = []
    for d in extra_dirs or []:
        if d:
            candidates.append(("最近目录", Path(d)))

    for env_key in ("ANTIGRAVITY_WORKSPACE_ROOT", "WORKSPACE_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(("当前工作区", Path(val)))

    cwd = Path.cwd()
    candidates.append(("当前目录", cwd))
    home = Path.home()
    candidates.extend(
        [
            ("桌面", home / "Desktop"),
            ("文档", home / "Documents"),
            ("下载", home / "Downloads"),
            ("用户主目录", home),
        ]
    )

    seen: set[str] = set()
    roots: list[dict[str, str]] = []
    for label, path in candidates:
        try:
            resolved = str(path.expanduser().resolve())
        except OSError:
            continue
        norm = os.path.normcase(resolved)
        if norm in seen or not Path(resolved).is_dir():
            continue
        seen.add(norm)
        display = label if label != "最近目录" else Path(resolved).name or resolved
        roots.append({"label": display, "path": resolved})
    return roots


def list_directory(dir_path: str) -> dict[str, Any]:
    target = Path(dir_path or str(Path.home())).expanduser()
    if not target.exists():
        raise ValueError(f"目录不存在：{target}")
    if target.is_file():
        target = target.parent
    if not target.is_dir():
        raise ValueError(f"不是有效目录：{target}")
    resolved = target.resolve()

    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        entries = list(resolved.iterdir())
    except OSError as exc:
        raise ValueError(f"无法读取目录：{exc}") from exc

    for entry in entries:
        name = entry.name
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if name in SKIP_DIRS or name.startswith("."):
                continue
            dirs.append({"name": name, "path": str(entry), "kind": "dir"})
        elif entry.is_file():
            ext = entry.suffix.lower()
            if ext in TEXT_EXTENSIONS or name in {"README", "LICENSE", "Makefile"}:
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                files.append(
                    {
                        "name": name,
                        "path": str(entry),
                        "kind": "file",
                        "size_bytes": stat.st_size,
                        "ext": ext,
                    }
                )

    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())
    items = (dirs + files)[:MAX_DIR_ITEMS]
    parent = str(resolved.parent) if resolved.parent != resolved else ""
    return {
        "path": str(resolved),
        "parent": parent,
        "items": items,
        "truncated": len(dirs) + len(files) > MAX_DIR_ITEMS,
    }


def _decode_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_document(file_path: str) -> dict[str, Any]:
    p = Path(file_path).expanduser()
    if not p.is_file():
        raise ValueError(f"文件不存在：{file_path}")
    stat = p.stat()
    truncated = stat.st_size > MAX_DOCUMENT_BYTES
    with p.open("rb") as f:
        raw = f.read(MAX_DOCUMENT_BYTES)
    text = clean_newlines(_decode_bytes(raw))

    paragraphs: list[dict[str, Any]] = []
    current_heading = ""
    blocks = re.split(r"\n\s*\n+", text)
    buffer_lines: list[str] = []

    def flush_buffer():
        if not buffer_lines:
            return
        body = "\n".join(buffer_lines).strip()
        buffer_lines.clear()
        if not body:
            return
        paragraphs.append(
            {
                "index": len(paragraphs),
                "heading": current_heading,
                "text": body,
                "char_count": len(body),
            }
        )

    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        lines = stripped.splitlines()
        if len(lines) == 1 and re.match(r"^#{1,6}\s+\S", lines[0]):
            flush_buffer()
            current_heading = re.sub(r"^#{1,6}\s+", "", lines[0]).strip()
            continue
        if re.match(r"^#{1,6}\s+\S", lines[0]):
            flush_buffer()
            current_heading = re.sub(r"^#{1,6}\s+", "", lines[0]).strip()
            rest = "\n".join(lines[1:]).strip()
            if rest:
                buffer_lines.append(rest)
                flush_buffer()
            continue

        if buffer_lines and sum(len(x) for x in buffer_lines) + len(stripped) < 700:
            buffer_lines.append(stripped)
        else:
            flush_buffer()
            buffer_lines.append(stripped)

    flush_buffer()
    if not paragraphs and text.strip():
        paragraphs.append(
            {"index": 0, "heading": "", "text": text.strip(), "char_count": len(text.strip())}
        )

    return {
        "path": str(p.resolve()),
        "name": p.name,
        "size_bytes": stat.st_size,
        "char_count": len(text),
        "truncated": truncated,
        "paragraphs": paragraphs,
    }


def clean_for_speech(
    text: str,
    skip_code: bool = True,
    strip_markdown: bool = True,
    strip_thinking: bool = True,
) -> str:
    cleaned = strip_thinking_blocks(text) if strip_thinking else clean_newlines(text)
    if skip_code:
        cleaned = FENCE_RE.sub("\n", cleaned)
    else:
        cleaned = re.sub(r"```[^\n]*\n?", "", cleaned)
        cleaned = cleaned.replace("```", "")

    if strip_markdown:
        cleaned = MD_IMAGE_RE.sub(lambda m: m.group(1).strip(), cleaned)
        cleaned = MD_LINK_RE.sub(lambda m: m.group(1).strip(), cleaned)
        cleaned = RAW_URL_RE.sub("", cleaned)
        cleaned = INLINE_CODE_RE.sub(r"\1", cleaned)
        cleaned = TABLE_SEP_RE.sub("", cleaned)
        cleaned = HR_RE.sub("\n", cleaned)
        cleaned = HEADING_RE.sub("", cleaned)
        cleaned = QUOTE_RE.sub("", cleaned)
        cleaned = LIST_MARKER_RE.sub("", cleaned)
        cleaned = EMPHASIS_RE.sub("", cleaned)
        cleaned = SINGLE_STAR_RE.sub(r"\1", cleaned)
        cleaned = HTML_TAG_RE.sub("", cleaned)
        cleaned = cleaned.replace("|", "，")

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def _split_segment(segment: str, max_chars: int, sep_pattern: str) -> list[str]:
    if len(segment) <= max_chars:
        return [segment]
    pieces = re.split(sep_pattern, segment)
    merged: list[str] = []
    cur = ""
    for piece in pieces:
        if not piece:
            continue
        if len(cur) + len(piece) <= max_chars:
            cur += piece
        else:
            if cur.strip():
                merged.append(cur.strip())
            if len(piece) <= max_chars:
                cur = piece
            else:
                for i in range(0, len(piece), max_chars):
                    sub = piece[i : i + max_chars].strip()
                    if sub:
                        merged.append(sub)
                cur = ""
    if cur.strip():
        merged.append(cur.strip())
    return merged


def split_text_chunks(text: str, max_chars: int = 140) -> list[str]:
    max_chars = max(80, min(int(max_chars or 140), 1000))
    if not text.strip():
        return []

    sentence_chunks: list[str] = []
    for para in text.splitlines():
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            sentence_chunks.append(para)
            continue
        for sent in _split_segment(para, max_chars, r"(?<=[。！？；.!?;])"):
            if len(sent) <= max_chars:
                sentence_chunks.append(sent)
            else:
                sentence_chunks.extend(_split_segment(sent, max_chars, r"(?<=[，,、：:])"))

    final_chunks: list[str] = []
    buf = ""
    for item in sentence_chunks:
        sep = "\n" if buf else ""
        if len(buf) + len(sep) + len(item) <= max_chars:
            buf = f"{buf}{sep}{item}"
        else:
            if buf:
                final_chunks.append(buf)
            buf = item
    if buf:
        final_chunks.append(buf)
    return final_chunks


_MATCH_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def _norm_for_match(text: str) -> str:
    cleaned = clean_for_speech(text, skip_code=False, strip_markdown=True, strip_thinking=False)
    return _MATCH_STRIP_RE.sub("", cleaned).lower()


def match_clipboard_to_conversation_reply(
    store: Store,
    conversation_id: str,
    clipboard_text: str,
) -> str:
    """Match clipboard text ONLY against assistant replies in `conversation_id`.

    Returns clean reply text (excluding any thinking/chrome) or "" if unmatched.
    """
    cid = (conversation_id or "").strip()
    if not cid:
        return ""
    norm_clip = _norm_for_match(clipboard_text)
    if len(norm_clip) < 2:
        return ""

    keys = [f"app:{cid}", f"ide:{cid}"]
    if not any(k in store.sessions for k in keys):
        store.scan(limit=100, include_children=False)

    assistant_msgs: list[str] = []
    for key in keys:
        if key not in store.sessions:
            continue
        try:
            data = store.get_messages(key, max_messages=80)
            assistant_msgs.extend(
                m["content"]
                for m in data.get("messages", [])
                if m.get("role") == "assistant" and m.get("content")
            )
        except Exception:
            continue

    if not assistant_msgs:
        return ""

    stripped_clip = strip_thinking_blocks(clipboard_text)
    norm_stripped_clip = _norm_for_match(stripped_clip)

    for msg_text in reversed(assistant_msgs):
        norm_msg = _norm_for_match(msg_text)
        if not norm_msg:
            continue
        if norm_clip == norm_msg or (norm_stripped_clip and norm_stripped_clip == norm_msg):
            return msg_text
        if len(norm_msg) >= 12 and norm_msg in norm_clip:
            return msg_text
        if norm_stripped_clip and len(norm_msg) >= 12:
            ratio = len(norm_stripped_clip) / len(norm_msg)
            if ratio >= 0.85 and norm_stripped_clip in norm_msg:
                return msg_text

    return ""

