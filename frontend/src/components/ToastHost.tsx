import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';

export interface ToastItem {
  id: string;
  kind: 'success' | 'info' | 'error';
  message: string;
  ttlMs?: number;
  actionLabel?: string;
  onAction?: () => void | Promise<void>;
}

interface ToastHostProps {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}

function ToastCard({ toast, onDismiss }: { toast: ToastItem; onDismiss: (id: string) => void }) {
  const [state, setState] = useState<'entering' | 'entered' | 'exiting'>('entering');
  const exitingRef = useRef(false);
  const ttl = toast.ttlMs ?? 5500;
  const remainingRef = useRef(ttl);
  const startedAtRef = useRef(Date.now());
  const timerRef = useRef<number | null>(null);

  const startExit = () => {
    if (exitingRef.current) return;
    exitingRef.current = true;
    setState('exiting');
    window.setTimeout(() => onDismiss(toast.id), 180);
  };

  const armTimer = (ms: number) => {
    if (ms <= 0) return;
    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(startExit, ms);
  };

  useEffect(() => {
    const raf = window.requestAnimationFrame(() => setState('entered'));
    if (ttl > 0) armTimer(ttl);
    return () => {
      window.cancelAnimationFrame(raf);
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  const pauseTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
      remainingRef.current = Math.max(400, remainingRef.current - (Date.now() - startedAtRef.current));
    }
  };

  const resumeTimer = () => {
    if (ttl > 0 && !exitingRef.current) {
      armTimer(remainingRef.current);
    }
  };

  return (
    <div
      className={`toast-card toast-${toast.kind}`}
      data-state={state}
      onPointerEnter={pauseTimer}
      onPointerLeave={resumeTimer}
    >
      {toast.kind === 'error' ? (
        <AlertTriangle size={16} style={{ flexShrink: 0 }} />
      ) : toast.kind === 'info' ? (
        <Info size={16} style={{ flexShrink: 0 }} />
      ) : (
        <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
      )}
      <span className="toast-msg">{toast.message}</span>
      {toast.actionLabel && toast.onAction ? (
        <button
          className="btn toast-action-btn"
          onClick={async () => {
            await toast.onAction?.();
            startExit();
          }}
        >
          {toast.actionLabel}
        </button>
      ) : null}
      <button className="toast-close" onClick={startExit} aria-label="关闭提示">
        <X size={14} />
      </button>
      {ttl > 0 ? (
        <div className="toast-progress" style={{ animationDuration: `${ttl}ms` }} />
      ) : null}
    </div>
  );
}

export function ToastHost({ toasts, onDismiss }: ToastHostProps) {
  if (toasts.length === 0) return null;

  return (
    <div className="toast-host" aria-live="polite">
      {toasts.map((t) => (
        <ToastCard key={t.id} toast={t} onDismiss={onDismiss} />
      ))}
    </div>
  );
}
