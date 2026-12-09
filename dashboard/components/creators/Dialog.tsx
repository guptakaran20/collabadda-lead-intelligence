"use client";
import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";
import { Card } from "@/components/ui";

/** Wider, scrollable variant of the Modal in prospect.tsx (forms with many fields). */
export function Dialog({ title, sub, onClose, children, width = 560 }: {
  title: string; sub?: string; onClose: () => void; children: ReactNode; width?: number;
}) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[2px]" onClick={onClose}>
      <div className="max-h-[90vh] w-full overflow-y-auto rounded-[20px] scroll-thin" style={{ maxWidth: width }} onClick={(e) => e.stopPropagation()}>
        <Card title={title} sub={sub} menu={false} right={<button className="icon-btn sm" onClick={onClose} aria-label="Close"><X size={13} /></button>}>
          {children}
        </Card>
      </div>
    </div>
  );
}

export function Field({ label, children, className = "" }: { label: string; children: ReactNode; className?: string }) {
  return (
    <label className={`flex min-w-0 flex-col gap-1 ${className}`}>
      <span className="eyebrow">{label}</span>
      {children}
    </label>
  );
}
