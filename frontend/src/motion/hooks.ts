import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

export type ThemeMode = 'system' | 'dark' | 'light';

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : false
  );

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  return reduced;
}

export function useTheme() {
  const [mode, setMode] = useState<ThemeMode>(
    () => (window.localStorage.getItem('lc_theme') as ThemeMode) || 'system'
  );

  useEffect(() => {
    window.localStorage.setItem('lc_theme', mode);
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const resolved = mode === 'system' ? (mq.matches ? 'dark' : 'light') : mode;
      document.documentElement.setAttribute('data-theme', resolved);
      document.documentElement.style.colorScheme = resolved;
    };
    apply();
    if (mode === 'system') {
      mq.addEventListener('change', apply);
      return () => mq.removeEventListener('change', apply);
    }
  }, [mode]);

  const cycleTheme = useCallback(() => {
    setMode((m) => (m === 'system' ? 'light' : m === 'light' ? 'dark' : 'system'));
  }, []);

  return { mode, setMode, cycleTheme };
}

export type PresenceState = 'entering' | 'entered' | 'exiting';

/**
 * Interruptible presence hook: keeps last non-null value during exit animation,
 * and immediately cancels exit if re-opened mid-flight.
 */
export function usePresence<T>(value: T | null, exitMs = 220): { rendered: T | null; state: PresenceState } {
  const [rendered, setRendered] = useState<T | null>(value);
  const [state, setState] = useState<PresenceState>(value ? 'entered' : 'exiting');
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    if (value !== null && value !== undefined) {
      setRendered(value);
      setState('entering');
      let raf2 = 0;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => {
          setState('entered');
        });
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        if (raf2) window.cancelAnimationFrame(raf2);
      };
    }

    if (rendered !== null) {
      setState('exiting');
      timerRef.current = window.setTimeout(() => {
        setRendered(null);
        timerRef.current = null;
      }, exitMs);
    }
  }, [value, exitMs]);

  return { rendered, state };
}

/**
 * Compositor-only FLIP grid/list reordering hook (<= 36 items, interruptible WAAPI).
 */
export function useFlipGrid(
  containerRef: React.RefObject<HTMLElement | null>,
  depsKey: string
) {
  const reduced = usePrefersReducedMotion();
  const prevRectsRef = useRef<Map<string, DOMRect>>(new Map());
  const animsRef = useRef<Animation[]>([]);

  useLayoutEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const nodes = Array.from(el.querySelectorAll<HTMLElement>('[data-flip-id]'));
    const nextRects = new Map<string, DOMRect>();
    for (const node of nodes) {
      const id = node.dataset.flipId;
      if (id) nextRects.set(id, node.getBoundingClientRect());
    }

    if (!reduced && nodes.length <= 36 && prevRectsRef.current.size > 0) {
      for (const a of animsRef.current) a.cancel();
      animsRef.current = [];

      for (const node of nodes) {
        const id = node.dataset.flipId;
        if (!id) continue;
        const prev = prevRectsRef.current.get(id);
        const next = nextRects.get(id);
        if (!prev || !next) continue;
        const dx = prev.left - next.left;
        const dy = prev.top - next.top;
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;

        const anim = node.animate(
          [
            { transform: `translate3d(${dx}px, ${dy}px, 0)` },
            { transform: 'translate3d(0, 0, 0)' },
          ],
          {
            duration: 240,
            easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          }
        );
        animsRef.current.push(anim);
      }
    }

    prevRectsRef.current = nextRects;
  }, [containerRef, depsKey, reduced]);
}

/**
 * 1:1 pointer-tracking sheet drag-to-dismiss with rubber-band resistance.
 */
export function useSheetDrag(
  sheetRef: React.RefObject<HTMLElement | null>,
  onDismiss: () => void,
  axis: 'x' | 'y'
) {
  const dragState = useRef<{
    active: boolean;
    startPos: number;
    startTime: number;
    lastDelta: number;
  }>({ active: false, startPos: 0, startTime: 0, lastDelta: 0 });

  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      const target = e.target as HTMLElement;
      if (target.closest('button, input, textarea, select, a')) return;
      const el = sheetRef.current;
      if (!el) return;
      dragState.current = {
        active: true,
        startPos: axis === 'y' ? e.clientY : e.clientX,
        startTime: performance.now(),
        lastDelta: 0,
      };
      el.style.transition = 'none';
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    [sheetRef, axis]
  );

  const onPointerMove = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      if (!dragState.current.active) return;
      const el = sheetRef.current;
      if (!el) return;
      const cur = axis === 'y' ? e.clientY : e.clientX;
      const raw = cur - dragState.current.startPos;
      const delta = raw < 0 ? raw * 0.18 : raw;
      dragState.current.lastDelta = raw;
      el.style.transform =
        axis === 'y' ? `translate3d(0, ${delta}px, 0)` : `translate3d(${delta}px, 0, 0)`;
    },
    [sheetRef, axis]
  );

  const finishDrag = useCallback(() => {
    if (!dragState.current.active) return;
    dragState.current.active = false;
    const el = sheetRef.current;
    const raw = dragState.current.lastDelta;
    const dt = Math.max(1, performance.now() - dragState.current.startTime);
    const velocity = raw / dt;

    if (raw > 90 || velocity > 0.6) {
      if (el) {
        el.style.transition = '';
      }
      onDismiss();
      return;
    }
    if (el) {
      el.style.transition = '';
      el.style.transform = '';
    }
  }, [sheetRef, onDismiss]);

  return {
    onPointerDown,
    onPointerMove,
    onPointerUp: finishDrag,
    onPointerCancel: finishDrag,
  };
}
