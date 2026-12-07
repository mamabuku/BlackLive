import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { usePrefersReducedMotion } from './hooks';

export function Collapse({ open, children }: { open: boolean; children: React.ReactNode }) {
  return (
    <div className={`collapse-grid ${open ? 'is-open' : ''}`} aria-hidden={!open}>
      <div className="collapse-inner" {...(!open ? ({ inert: '' } as Record<string, string>) : {})}>
        {children}
      </div>
    </div>
  );
}

export function AnimatedNumber({ value, suffix = '' }: { value: number; suffix?: string }) {
  const reduced = usePrefersReducedMotion();
  const [display, setDisplay] = useState(value);
  const currentRef = useRef(value);

  useEffect(() => {
    if (reduced) {
      currentRef.current = value;
      setDisplay(value);
      return;
    }
    const from = currentRef.current;
    const to = value;
    if (from === to) return;

    const start = performance.now();
    const duration = 240;
    let raf = 0;

    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = Math.round(from + (to - from) * eased);
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        raf = window.requestAnimationFrame(tick);
      }
    };
    raf = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(raf);
  }, [value, reduced]);

  return (
    <span className="tabular-nums">
      {display}
      {suffix}
    </span>
  );
}

export interface PillOption<T extends string> {
  value: T;
  label: React.ReactNode;
  title?: string;
}

export function SlidingPills<T extends string>({
  options,
  value,
  onChange,
  variant = 'solid',
}: {
  options: PillOption<T>[];
  value: T;
  onChange: (val: T) => void;
  variant?: 'solid' | 'dim';
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [indicator, setIndicator] = useState<{ left: number; width: number; ready: boolean }>({
    left: 0,
    width: 0,
    ready: false,
  });

  const measure = () => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const activeBtn = wrap.querySelector<HTMLButtonElement>('[data-active="true"]');
    if (!activeBtn) return;
    setIndicator({
      left: activeBtn.offsetLeft,
      width: activeBtn.offsetWidth,
      ready: true,
    });
  };

  const labelsKey = options.map((o) => String(o.label)).join('|');

  useLayoutEffect(() => {
    measure();
  }, [value, options.length, labelsKey]);

  useEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(measure);
    ro.observe(wrap);
    wrap.querySelectorAll('button').forEach((btn) => ro.observe(btn));
    return () => ro.disconnect();
  }, [labelsKey]);

  return (
    <div ref={wrapRef} className={`sliding-pills sliding-pills-${variant}`}>
      {indicator.ready ? (
        <div
          className="sliding-pills-indicator"
          style={{
            width: indicator.width,
            transform: `translate3d(${indicator.left}px, 0, 0)`,
          }}
        />
      ) : null}
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            data-active={active ? 'true' : 'false'}
            className={`sliding-pill-btn ${active ? 'active' : ''}`}
            onClick={() => onChange(opt.value)}
            title={opt.title}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

export function TimelineScrubber({
  duration,
  start,
  end,
  onChange,
  onPreviewSeek,
}: {
  duration: number;
  start: number;
  end: number;
  onChange: (start: number, end: number) => void;
  onPreviewSeek?: (sec: number) => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const safeDur = Math.max(10, duration || 60);
  const minSpan = 5;

  const dragRef = useRef<{
    mode: 'left' | 'right' | 'window' | null;
    startX: number;
    initStart: number;
    initEnd: number;
  }>({ mode: null, startX: 0, initStart: start, initEnd: end });

  const beginDrag = (mode: 'left' | 'right' | 'window') => (e: React.PointerEvent) => {
    e.stopPropagation();
    dragRef.current = { mode, startX: e.clientX, initStart: start, initEnd: end };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };

  const onMove = (e: React.PointerEvent) => {
    const mode = dragRef.current.mode;
    const track = trackRef.current;
    if (!mode || !track) return;
    const rect = track.getBoundingClientRect();
    if (rect.width <= 0) return;
    const dxSec = ((e.clientX - dragRef.current.startX) / rect.width) * safeDur;
    const { initStart, initEnd } = dragRef.current;

    if (mode === 'left') {
      const nextS = Math.max(0, Math.min(initEnd - minSpan, Math.round(initStart + dxSec)));
      onChange(nextS, initEnd);
      onPreviewSeek?.(nextS);
    } else if (mode === 'right') {
      const nextE = Math.min(safeDur, Math.max(initStart + minSpan, Math.round(initEnd + dxSec)));
      onChange(initStart, nextE);
      onPreviewSeek?.(nextE);
    } else {
      const span = initEnd - initStart;
      const nextS = Math.max(0, Math.min(safeDur - span, Math.round(initStart + dxSec)));
      onChange(nextS, nextS + span);
      onPreviewSeek?.(nextS);
    }
  };

  const endDrag = () => {
    dragRef.current.mode = null;
  };

  const leftPct = Math.max(0, Math.min(100, (start / safeDur) * 100));
  const rightPct = Math.max(leftPct, Math.min(100, (end / safeDur) * 100));

  return (
    <div
      ref={trackRef}
      className="timeline-scrubber"
      onPointerMove={onMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
    >
      <div className="timeline-track-bg" />
      <div
        className="timeline-window"
        style={{ left: `${leftPct}%`, width: `${Math.max(2, rightPct - leftPct)}%` }}
        onPointerDown={beginDrag('window')}
        title="拖动调整整段区间"
      >
        <div
          className="timeline-handle timeline-handle-left"
          onPointerDown={beginDrag('left')}
          title="拖动调整起点"
        />
        <div
          className="timeline-handle timeline-handle-right"
          onPointerDown={beginDrag('right')}
          title="拖动调整终点"
        />
      </div>
    </div>
  );
}
