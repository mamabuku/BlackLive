import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Film, FolderKanban, Gem, Monitor, Moon, Radio, Rocket, Sun } from 'lucide-react';
import type { HealthInfo, NavTab } from '../api/client';
import type { ThemeMode } from '../motion/hooks';
import { AnimatedNumber } from '../motion/Primitives';

interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  onOpenRuntimeStatus?: () => void;
  basketCount: number;
  basketBumpKey: number;
  clipsCount: number;
  busyCount: number;
  health: HealthInfo | null;
  themeMode: ThemeMode;
  onCycleTheme: () => void;
}

const NAV_ITEMS: { id: NavTab; label: string; shortLabel: string; icon: typeof Radio }[] = [
  { id: 'clips', label: '成片库', shortLabel: '成片', icon: Film },
  { id: 'monitor', label: '导入与跟播', shortLabel: '跟播', icon: Radio },
  { id: 'sessions', label: '原片找片段', shortLabel: '原片', icon: FolderKanban },
  { id: 'publish', label: '投流篮与打包', shortLabel: '投流篮', icon: Rocket },
  { id: 'assets', label: '词库与设置', shortLabel: '设置', icon: Gem },
];

export function Sidebar({
  activeTab,
  onSelectTab,
  onOpenRuntimeStatus,
  basketCount,
  basketBumpKey,
  clipsCount,
  busyCount,
  health,
  themeMode,
  onCycleTheme,
}: SidebarProps) {
  const navRef = useRef<HTMLElement>(null);
  const [pill, setPill] = useState<{ top: number; height: number; ready: boolean }>({
    top: 0,
    height: 0,
    ready: false,
  });

  useLayoutEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const activeEl = nav.querySelector<HTMLButtonElement>('[data-active="true"]');
    if (!activeEl) return;
    setPill({ top: activeEl.offsetTop, height: activeEl.offsetHeight, ready: true });
  }, [activeTab, clipsCount, basketCount]);

  useEffect(() => {
    const nav = navRef.current;
    if (!nav || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      const activeEl = nav.querySelector<HTMLButtonElement>('[data-active="true"]');
      if (activeEl) setPill({ top: activeEl.offsetTop, height: activeEl.offsetHeight, ready: true });
    });
    ro.observe(nav);
    nav.querySelectorAll('.nav-item').forEach((el) => ro.observe(el));
    return () => ro.disconnect();
  }, []);

  const ThemeIcon = themeMode === 'light' ? Sun : themeMode === 'dark' ? Moon : Monitor;
  const themeLabel = themeMode === 'light' ? '浅色' : themeMode === 'dark' ? '深色' : '跟随系统';

  const getBadge = (id: NavTab) => {
    if (id === 'clips') return clipsCount;
    if (id === 'publish') return basketCount;
    return 0;
  };

  return (
    <>
      <aside className="sidebar">
        <div className="sidebar-brand">
          <span className="brand-dot" />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: 15 }}>BlackLive</div>
            <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>千川切片工作台</div>
          </div>
          <button
            className="btn"
            style={{ padding: '5px 7px' }}
            onClick={onCycleTheme}
            title={`外观：${themeLabel}（点击切换）`}
            aria-label={`切换外观（当前：${themeLabel}）`}
          >
            <ThemeIcon size={14} />
          </button>
        </div>

        <nav ref={navRef} className="sidebar-nav">
          {pill.ready ? (
            <div
              className="nav-active-pill"
              style={{ height: pill.height, transform: `translate3d(0, ${pill.top}px, 0)` }}
            />
          ) : null}
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            const badge = getBadge(item.id);
            return (
              <button
                key={item.id}
                data-active={active ? 'true' : 'false'}
                className={`nav-item ${active ? 'active' : ''}`}
                onClick={() => onSelectTab(item.id)}
              >
                <Icon size={16} />
                <span style={{ flex: 1, textAlign: 'left' }}>{item.label}</span>
                {badge > 0 ? (
                  <span
                    key={item.id === 'publish' ? `b_${basketBumpKey}` : undefined}
                    className={`nav-badge ${item.id === 'publish' && basketBumpKey > 0 ? 'badge-bump' : ''}`}
                  >
                    <AnimatedNumber value={badge} />
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          {busyCount > 0 ? (
            <div className="status-chip" style={{ color: 'var(--gold-ink)' }}>
              <span className="status-dot-ok" style={{ background: 'var(--gold)', boxShadow: '0 0 8px var(--gold)' }} />
              <span>正在生成 {busyCount} 条成片</span>
            </div>
          ) : null}
          <button
            type="button"
            className="status-chip status-chip-btn"
            onClick={() => (onOpenRuntimeStatus ? onOpenRuntimeStatus() : onSelectTab('assets'))}
            title="点击查看运行环境与连接状态"
          >
            <span className={health?.llm_configured ? 'status-dot-ok' : 'status-dot-neutral'} />
            <span>{health?.llm_configured ? 'AI 顾问已连接' : '本地免 Key 模式'}</span>
          </button>
        </div>
      </aside>

      {/* Mobile Topbar & Bottom Tabbar */}
      <header className="mobile-topbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className="brand-dot" />
          <strong style={{ fontSize: 15 }}>BlackLive</strong>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button
            type="button"
            className="btn"
            style={{ padding: '5px 9px', fontSize: 12 }}
            onClick={() => (onOpenRuntimeStatus ? onOpenRuntimeStatus() : onSelectTab('assets'))}
          >
            <span className={health?.llm_configured ? 'status-dot-ok' : 'status-dot-neutral'} />
            <span>{health?.llm_configured ? 'AI 已连接' : '免 Key 模式'}</span>
          </button>
          <button
            className="btn"
            style={{ padding: '5px 8px' }}
            onClick={onCycleTheme}
            aria-label={`切换外观（当前：${themeLabel}）`}
          >
            <ThemeIcon size={14} />
          </button>
        </div>
      </header>

      <nav className="mobile-tabbar" aria-label="主导航">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          const badge = getBadge(item.id);
          return (
            <button
              key={item.id}
              className={`mobile-tab-btn ${active ? 'active' : ''}`}
              onClick={() => onSelectTab(item.id)}
            >
              <Icon size={18} />
              <span>{item.shortLabel}</span>
              {badge > 0 ? <span className="mobile-tab-badge tabular-nums">{badge}</span> : null}
            </button>
          );
        })}
      </nav>
    </>
  );
}
