import React from "react";
import * as Slider from "@radix-ui/react-slider";
import * as Switch from "@radix-ui/react-switch";
import * as Tooltip from "@radix-ui/react-tooltip";
import { X } from "lucide-react";
import type { ToastItem } from "../types";

export function Tip({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  if (!label) return <>{children}</>;
  return (
    <Tooltip.Root delayDuration={280}>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          sideOffset={5}
          className="z-50 max-w-[240px] rounded-md border border-[var(--vr-border)] bg-[var(--vr-bg-2)] px-2.5 py-1 text-[11px] leading-snug text-[var(--vr-fg)] shadow-md select-none"
        >
          {label}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function RadixSlider({
  value,
  max = 100,
  step = 1,
  disabled = false,
  onValueChange,
  onValueCommit,
  className = "",
  ariaLabel,
}: {
  value: number;
  max?: number;
  step?: number;
  disabled?: boolean;
  onValueChange?: (val: number) => void;
  onValueCommit?: (val: number) => void;
  className?: string;
  ariaLabel?: string;
}) {
  const safeMax = Math.max(0.001, max);
  const clamped = Math.max(0, Math.min(value, safeMax));
  return (
    <Slider.Root
      className={`relative flex items-center select-none touch-none h-4 ${disabled ? "opacity-45 cursor-not-allowed" : "cursor-pointer"} ${className}`}
      value={[clamped]}
      max={safeMax}
      step={step}
      disabled={disabled}
      aria-label={ariaLabel}
      onValueChange={(vals) => onValueChange?.(vals[0] ?? 0)}
      onValueCommit={(vals) => onValueCommit?.(vals[0] ?? 0)}
    >
      <Slider.Track className="relative grow h-1 rounded-full bg-[var(--vr-bg-3)] overflow-hidden">
        <Slider.Range className="absolute h-full rounded-full bg-[var(--vr-accent)]" />
      </Slider.Track>
      <Slider.Thumb className="block w-3 h-3 rounded-full bg-[var(--vr-accent)] border-2 border-[var(--vr-bg)] shadow transition-transform hover:scale-110 focus:outline-none" />
    </Slider.Root>
  );
}

export function RadixSwitch({
  checked,
  onCheckedChange,
  id,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  id?: string;
}) {
  return (
    <Switch.Root
      id={id}
      checked={checked}
      onCheckedChange={onCheckedChange}
      className={`relative inline-flex h-[18px] w-[32px] shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
        checked
          ? "border-[var(--vr-accent)] bg-[var(--vr-accent)]"
          : "border-[var(--vr-border)] bg-[var(--vr-bg-3)]"
      }`}
    >
      <Switch.Thumb
        className={`pointer-events-none block h-3.5 w-3.5 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-[15px]" : "translate-x-[1px]"
        }`}
      />
    </Switch.Root>
  );
}

export function SoundWave({ active = true }: { active?: boolean }) {
  if (!active) return null;
  return (
    <span className="inline-flex items-end gap-[2px] h-3 shrink-0" aria-hidden="true">
      <span className="vr-wave-bar" style={{ animationDelay: "0ms" }} />
      <span className="vr-wave-bar" style={{ animationDelay: "180ms" }} />
      <span className="vr-wave-bar" style={{ animationDelay: "360ms" }} />
    </span>
  );
}

export function ToastOverlay({
  toast,
  onDismiss,
}: {
  toast: ToastItem | null;
  onDismiss: () => void;
}) {
  if (!toast) return null;
  return (
    <div className="pointer-events-none fixed inset-x-2 bottom-[84px] z-40 flex justify-center">
      <div
        role="status"
        className={`pointer-events-auto flex items-center gap-2 max-w-full rounded-lg border px-2.5 py-1.5 text-[11.5px] shadow-lg backdrop-blur-md transition-all ${
          toast.isError
            ? "border-[var(--vr-danger-fg)]/40 bg-[var(--vr-bg-2)] text-[var(--vr-danger-fg)]"
            : "border-[var(--vr-border)] bg-[var(--vr-bg-2)]/95 text-[var(--vr-fg)]"
        }`}
      >
        <span className="truncate whitespace-pre-wrap leading-snug">{toast.text}</span>
        {toast.actionLabel && toast.onAction && (
          <button
            type="button"
            onClick={() => {
              const fn = toast.onAction;
              onDismiss();
              fn?.();
            }}
            className="shrink-0 rounded bg-[var(--vr-accent)] px-2 py-0.5 text-[11px] font-medium text-[var(--vr-accent-fg)] hover:opacity-90 cursor-pointer"
          >
            {toast.actionLabel}
          </button>
        )}
        <button
          type="button"
          onClick={onDismiss}
          title="关闭"
          className="shrink-0 rounded p-0.5 text-[var(--vr-fg-2)] hover:bg-[var(--vr-bg-3)] cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}
