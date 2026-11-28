import type { TTSProfile } from "../types";

export function formatTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function base64ToBlob(b64: string, mime: string): Blob {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

export function isProfileConfigured(p: TTSProfile): boolean {
  const s = p.settings || {};
  if (p.provider_type === "doubao_v3") {
    if (s.auth_mode === "app_token") {
      return Boolean(String(s.app_id || "").trim() && String(s.access_token || "").trim());
    }
    return Boolean(String(s.api_key || "").trim());
  }
  if (p.provider_type === "doubao_v1") {
    return Boolean(String(s.app_id || "").trim() && String(s.access_token || "").trim());
  }
  if (p.provider_type === "openai_compat") {
    const base = String(s.base_url || "").trim();
    const isLocal = base.includes("127.0.0.1") || base.includes("localhost");
    return Boolean(base) && (isLocal || Boolean(String(s.api_key || "").trim()));
  }
  return Boolean(String(s.api_key || "").trim());
}

/**
 * Strip noisy Markdown shells & file:// links for clean readable UI aligned 1:1 with TTS.
 */
export function formatReadableDisplay(raw: string): string {
  let out = raw.replace(/\r\n?/g, "\n");
  out = out.replace(/!\[([^\]]*)\]\([^)]+\)/g, "$1");
  out = out.replace(/\[([^\]]+)\]\((?:https?|file):\/\/[^)]+\)/g, "$1");
  out = out.replace(/`([^`\n]+)`/g, "$1");
  out = out.replace(/^\s{0,3}#{1,6}\s+/gm, "");
  out = out.replace(/^\s*>\s?/gm, "");
  out = out.replace(/(\*\*\*|\*\*|___|__|~~)/g, "");
  out = out.replace(/(?<!\w)\*([^*\n]+)\*(?!\w)/g, "$1");
  out = out.replace(/\n{3,}/g, "\n\n");
  return out.trim();
}

export interface ReadablePara {
  index: number;
  text: string;
  startOffset: number;
  endOffset: number;
}

export function splitReadableParagraphs(displayText: string): ReadablePara[] {
  const paras: ReadablePara[] = [];
  const re = /[^\n]+(?:\n(?![ \t]*\n)[^\n]+)*/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(displayText)) !== null) {
    const txt = m[0].trim();
    if (!txt) continue;
    paras.push({
      index: paras.length,
      text: txt,
      startOffset: m.index,
      endOffset: m.index + m[0].length,
    });
  }
  if (paras.length === 0 && displayText.trim()) {
    paras.push({ index: 0, text: displayText.trim(), startOffset: 0, endOffset: displayText.length });
  }
  return paras;
}

const ALNUM_CHAR_RE = /[\p{L}\p{N}]/u;
const CJK_CHAR_RE = /[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/;
const SENTENCE_STOP_RE = /[。！？.!?;；]/;
const CLAUSE_PAUSE_RE = /[，,、：:\-—]/;
const SYNTAX_SKIP_RE = /[*_`#>]/;

function normalizeWithOrigMap(text: string): { norm: string; origIdx: number[] } {
  let norm = "";
  const origIdx: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ALNUM_CHAR_RE.test(ch)) {
      norm += ch.toLowerCase();
      origIdx.push(i);
    }
  }
  return { norm, origIdx };
}

export function findSpokenSpan(displayText: string, chunkText: string): [number, number] | null {
  if (!displayText || !chunkText) return null;
  const { norm: normRaw, origIdx } = normalizeWithOrigMap(displayText);
  const { norm: normChunk } = normalizeWithOrigMap(chunkText);
  if (normChunk.length < 2 || normRaw.length < 2) return null;

  const exactPos = normRaw.indexOf(normChunk);
  if (exactPos >= 0) {
    const endPos = exactPos + normChunk.length - 1;
    return [origIdx[exactPos], origIdx[endPos] + 1];
  }

  if (normChunk.length >= 20) {
    const head = normChunk.slice(0, 14);
    const tail = normChunk.slice(-14);
    const hIdx = normRaw.indexOf(head);
    if (hIdx >= 0) {
      const tIdx = normRaw.indexOf(tail, hIdx + head.length);
      if (tIdx >= hIdx && tIdx + tail.length - hIdx <= normChunk.length * 4 + 200) {
        return [origIdx[hIdx], origIdx[tIdx + tail.length - 1] + 1];
      }
    }
  }

  const lines = chunkText
    .split(/\r?\n/)
    .map((l) => normalizeWithOrigMap(l).norm)
    .filter((l) => l.length >= 4)
    .sort((a, b) => b.length - a.length);
  for (const ln of lines) {
    const p = normRaw.indexOf(ln);
    if (p >= 0) {
      return [origIdx[p], origIdx[p + ln.length - 1] + 1];
    }
  }
  return null;
}

export function buildWeightedTimeline(slice: string): { weights: number[]; total: number } {
  const weights: number[] = new Array(slice.length + 1);
  weights[0] = 0;
  let acc = 0;
  for (let i = 0; i < slice.length; i++) {
    const ch = slice[i];
    let w = 0.42;
    if (ch === "\n") {
      w = 2.6;
    } else if (SENTENCE_STOP_RE.test(ch)) {
      w = 3.2;
    } else if (CLAUSE_PAUSE_RE.test(ch)) {
      w = 1.8;
    } else if (SYNTAX_SKIP_RE.test(ch)) {
      w = 0;
    } else if (CJK_CHAR_RE.test(ch)) {
      w = 1.0;
    } else if (/\s/.test(ch)) {
      w = 0.15;
    }
    acc += w;
    weights[i + 1] = acc;
  }
  return { weights, total: Math.max(acc, 0.001) };
}

export function findLineBounds(slice: string, cursorIdx: number): [number, number] {
  const pos = Math.max(0, Math.min(cursorIdx, slice.length));
  let start = slice.lastIndexOf("\n", Math.max(0, pos - 1));
  start = start < 0 ? 0 : start + 1;
  let end = slice.indexOf("\n", pos);
  if (end < 0) end = slice.length;
  if (end - start > 75) {
    let subStart = start;
    for (let i = pos - 1; i >= start; i--) {
      if (pos - i > 20 && /[。！？；.!?;，,、\s]/.test(slice[i])) {
        subStart = i + 1;
        break;
      }
      if (pos - i >= 55) {
        subStart = i;
        break;
      }
    }
    let subEnd = end;
    for (let i = pos; i < end; i++) {
      if (i - subStart >= 35 && /[。！？；.!?;，,、\s]/.test(slice[i])) {
        subEnd = i + 1;
        break;
      }
      if (i - subStart >= 65) {
        subEnd = i + 1;
        break;
      }
    }
    return [subStart, subEnd];
  }
  return [start, end];
}
