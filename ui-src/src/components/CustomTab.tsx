import React from "react";
import { Play, Trash2 } from "lucide-react";

interface CustomTabProps {
  text: string;
  onChangeText: (val: string) => void;
  onRead: (text: string) => void;
}

export const CustomTab: React.FC<CustomTabProps> = ({ text, onChangeText, onRead }) => {
  return (
    <div className="flex flex-col gap-2.5">
      <textarea
        value={text}
        onChange={(e) => onChangeText(e.target.value)}
        placeholder="在此粘贴或输入任意文本，点击下方立即朗读..."
        className="min-h-[240px] w-full resize-y rounded-lg border border-[var(--vr-border)] bg-[var(--vr-bg)] p-2.5 text-[12.5px] leading-relaxed text-[var(--vr-fg)] outline-none focus:border-[var(--vr-accent)]"
      />
      <div className="flex items-center justify-between">
        <span className="text-[11px] text-[var(--vr-fg-2)]">{text.length} 字</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onChangeText("")}
            className="inline-flex items-center gap-1 rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2.5 py-1 text-[12px] hover:bg-[var(--vr-bg-3)] cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" /> 清空
          </button>
          <button
            type="button"
            onClick={() => onRead(text)}
            className="inline-flex items-center gap-1 rounded-md bg-[var(--vr-accent)] px-3 py-1 text-[12px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
          >
            <Play className="w-3.5 h-3.5 fill-current" /> 立即朗读
          </button>
        </div>
      </div>
    </div>
  );
};
