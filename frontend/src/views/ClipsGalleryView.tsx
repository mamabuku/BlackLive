import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCheck,
  Download,
  FileArchive,
  LayoutGrid,
  List,
  Loader2,
  Play,
  Rocket,
  RotateCcw,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Star,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import type { ClipItem, ProductItem, SessionItem } from '../api/client';
import { ClipCard } from '../components/ClipCard';
import { useFlipGrid, usePresence } from '../motion/hooks';
import { Collapse, SlidingPills } from '../motion/Primitives';

type FilterTab = 'all' | 'basket' | 'safe' | 'fission' | 'trash';
type ViewMode = 'gallery' | 'list';
type SortMode = 'newest' | 'score_desc' | 'score_asc' | 'dur_desc' | 'dur_asc';

function getDurBadge(sec: number): { label: string; cls: string } {
  if (sec >= 30 && sec <= 55) return { label: '挂车黄金带', cls: 'badge-safe' };
  if (sec >= 18 && sec < 30) return { label: '引流带', cls: 'badge-vision' };
  return { label: sec < 18 ? '偏短' : '偏长', cls: 'badge-vision' };
}

interface ClipsGalleryViewProps {
  sessions: SessionItem[];
  activeSessionId: string;
  onSelectSession: (id: string) => void;
  clips: ClipItem[];
  trashedCount: number;
  basketCount: number;
  products: ProductItem[];
  onEdit: (clip: ClipItem) => void;
  onFission: (clip: ClipItem) => void;
  onToggleBasket: (clip: ClipItem) => void;
  onExportJianying: (clip: ClipItem) => void;
  onFixRisk: (clip: ClipItem) => void;
  onBatchBasket: () => void;
  onDeleteClip: (clipId: string) => Promise<void>;
  onBatchDelete: (clipIds: string[]) => Promise<void>;
  onBatchStatus: (clipIds: string[], status: 'basket' | 'pending') => Promise<void>;
  onRestoreOne: (clipId: string) => Promise<void>;
  onPurgeOne: (clipId: string) => Promise<void>;
  onEmptyTrash: () => Promise<void>;
  onOpenPublish: () => void;
  onPickUpload: () => void;
  fissioningId: string | null;
  jianyingClipId: string | null;
}

export function ClipsGalleryView({
  sessions,
  activeSessionId,
  onSelectSession,
  clips,
  trashedCount,
  basketCount,
  products,
  onEdit,
  onFission,
  onToggleBasket,
  onExportJianying,
  onFixRisk,
  onBatchBasket,
  onDeleteClip,
  onBatchDelete,
  onBatchStatus,
  onRestoreOne,
  onPurgeOne,
  onEmptyTrash,
  onOpenPublish,
  onPickUpload,
  fissioningId,
  jianyingClipId,
}: ClipsGalleryViewProps) {
  const [filterTab, setFilterTab] = useState<FilterTab>('all');
  const [viewMode, setViewMode] = useState<ViewMode>(
    () => (window.localStorage.getItem('lc_view_mode') as ViewMode) || 'gallery'
  );
  const [sortMode, setSortMode] = useState<SortMode>(
    () => (window.localStorage.getItem('lc_sort_mode') as SortMode) || 'newest'
  );
  const [query, setQuery] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [confirmEmptyTrash, setConfirmEmptyTrash] = useState(false);
  const [previewClip, setPreviewClip] = useState<ClipItem | null>(null);
  const previewPresence = usePresence(previewClip, 180);
  const [advisorDismissed, setAdvisorDismissed] = useState(false);
  const gridRef = useRef<HTMLDivElement>(null);

  const isTrashView = activeSessionId === '__trash__';

  useEffect(() => {
    window.localStorage.setItem('lc_view_mode', viewMode);
  }, [viewMode]);

  useEffect(() => {
    window.localStorage.setItem('lc_sort_mode', sortMode);
  }, [sortMode]);

  useEffect(() => {
    const valid = new Set(clips.map((c) => c.id));
    setSelectedIds((prev) => prev.filter((id) => valid.has(id)));
  }, [clips]);

  useEffect(() => {
    if (!previewClip) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewClip(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [previewClip]);

  const activeSession = sessions.find((s) => s.id === activeSessionId);
  const isBusy =
    activeSession &&
    ['processing', 'transcribing', 'selecting', 'rendering'].includes(activeSession.status);

  const failedSessions = useMemo(() => {
    if (isTrashView) return [];
    if (activeSession) {
      return activeSession.status === 'failed' ? [activeSession] : [];
    }
    return sessions.filter((s) => s.status === 'failed');
  }, [activeSession, sessions, isTrashView]);

  const counts = useMemo(
    () => ({
      all: clips.length,
      basket: clips.filter((c) => c.review_status === 'basket').length,
      safe: clips.filter((c) => !c.risk_words || c.risk_words.length === 0).length,
      fission: clips.filter((c) => Boolean(c.parent_clip_id)).length,
    }),
    [clips]
  );

  const eligibleToBasketCount = useMemo(
    () =>
      clips.filter(
        (c) =>
          c.status === 'completed' &&
          c.review_status !== 'basket' &&
          c.score >= 82 &&
          c.duration_sec >= 18 &&
          (!c.risk_words || c.risk_words.length === 0)
      ).length,
    [clips]
  );

  const riskClips = useMemo(
    () => clips.filter((c) => Array.isArray(c.risk_words) && c.risk_words.length > 0),
    [clips]
  );

  const filteredClips = useMemo(() => {
    let list = clips;
    if (!isTrashView) {
      if (filterTab === 'basket') list = list.filter((c) => c.review_status === 'basket');
      else if (filterTab === 'safe') list = list.filter((c) => !c.risk_words || c.risk_words.length === 0);
      else if (filterTab === 'fission') list = list.filter((c) => Boolean(c.parent_clip_id));
    }

    const q = query.trim().toLowerCase();
    if (q) {
      list = list.filter((c) =>
        `${c.title} ${c.hook_text} ${c.selling_angle}`.toLowerCase().includes(q)
      );
    }

    const sorted = [...list];
    if (sortMode === 'score_desc') sorted.sort((a, b) => b.score - a.score);
    else if (sortMode === 'score_asc') sorted.sort((a, b) => a.score - b.score);
    else if (sortMode === 'dur_desc') sorted.sort((a, b) => b.duration_sec - a.duration_sec);
    else if (sortMode === 'dur_asc') sorted.sort((a, b) => a.duration_sec - b.duration_sec);
    return sorted;
  }, [clips, isTrashView, filterTab, query, sortMode]);

  const flipKey = filteredClips.map((c) => c.id).join(',');
  useFlipGrid(gridRef, `${viewMode}:${flipKey}`);

  const toggleFilter = (tab: FilterTab) => {
    if (tab === 'trash') {
      onSelectSession(isTrashView ? '__all__' : '__trash__');
      setFilterTab('all');
      return;
    }
    if (isTrashView) onSelectSession('__all__');
    setFilterTab((cur) => (cur === tab && tab !== 'all' ? 'all' : tab));
  };

  const toggleScoreSort = () =>
    setSortMode((m) => (m === 'score_desc' ? 'score_asc' : 'score_desc'));
  const toggleDurSort = () =>
    setSortMode((m) => (m === 'dur_desc' ? 'dur_asc' : 'dur_desc'));

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">{isTrashView ? '回收站' : '成片库'}</h1>
          <p className="page-subtitle">
            {isTrashView
              ? '误删的成片可随时一键恢复，确认不再需要后再彻底清理释放空间。'
              : '系统已自动裁边、加卡拉 OK 字幕并完成违禁词预检，挑出好片直接进投流篮。'}
          </p>
        </div>

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <button className="btn" onClick={onPickUpload}>
            <Upload size={14} />
            <span>导入录屏</span>
          </button>

          {!isTrashView ? (
            <>
              <select
                className="session-select"
                value={activeSessionId}
                onChange={(e) => onSelectSession(e.target.value)}
              >
                <option value="__all__">全部场次成片</option>
                <option value="__live__">跟播实时分段</option>
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>

              {clips.length > 0 ? (
                <SlidingPills
                  variant="solid"
                  value={viewMode}
                  onChange={setViewMode}
                  options={[
                    { value: 'gallery', label: <><LayoutGrid size={14} /><span>画廊</span></>, title: '竖屏画廊' },
                    { value: 'list', label: <><List size={14} /><span>列表</span></>, title: '紧凑列表' },
                  ]}
                />
              ) : null}

              {eligibleToBasketCount > 0 ? (
                <button className="btn btn-gold" onClick={onBatchBasket}>
                  <CheckCheck size={15} />
                  <span>一键挑好片入投流篮 ({eligibleToBasketCount})</span>
                </button>
              ) : basketCount > 0 ? (
                <button className="btn btn-gold" onClick={onOpenPublish}>
                  <Rocket size={15} />
                  <span>去投流篮打包 ({basketCount})</span>
                </button>
              ) : null}
            </>
          ) : (
            <>
              <button className="btn" onClick={() => onSelectSession('__all__')}>
                返回成片库
              </button>
              {clips.length > 0 ? (
                <button
                  className="btn btn-danger-soft"
                  onClick={async () => {
                    if (!confirmEmptyTrash) {
                      setConfirmEmptyTrash(true);
                      window.setTimeout(() => setConfirmEmptyTrash(false), 3000);
                      return;
                    }
                    setConfirmEmptyTrash(false);
                    await onEmptyTrash();
                  }}
                >
                  <Trash2 size={14} />
                  <span>{confirmEmptyTrash ? '再点一次彻底清空' : '清空回收站'}</span>
                </button>
              ) : null}
            </>
          )}
        </div>
      </div>

      {isBusy ? (
        <div className="pipeline-banner">
          <Loader2 size={16} className="spin-icon" />
          <span>{activeSession?.progress_msg || '正在执行智能切片流水线...'}</span>
        </div>
      ) : null}

      {failedSessions.map((fs) => (
        <div key={fs.id} className="pipeline-banner-error" role="alert">
          <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>场次「{fs.title}」切片处理失败：</strong>
            <span>{fs.progress_msg || '后台处理异常，请检查运行环境与日志'}</span>
          </div>
        </div>
      ))}

      <Collapse open={!isTrashView && !advisorDismissed && (eligibleToBasketCount > 0 || riskClips.length > 0)}>
        <div className="strategy-callout" style={{ alignItems: 'center' }}>
          <Sparkles size={15} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>投流建议：</strong>
            {eligibleToBasketCount > 0
              ? `当前有 ${eligibleToBasketCount} 条高分合规片（≥82分）尚未入篮，点右上角即可一键入篮打包。`
              : ''}
            {riskClips.length > 0
              ? ` 有 ${riskClips.length} 条成片含千川敏感词，建议点卡片上的「自动换合规词」处理后再投流。`
              : ''}
          </div>
          <button className="toast-close" onClick={() => setAdvisorDismissed(true)} aria-label="收起建议">
            <X size={14} />
          </button>
        </div>
      </Collapse>

      {(clips.length > 0 || trashedCount > 0) && !isTrashView ? (
        <div className="toolbar-strip">
          <div className="filter-tabs">
            <button
              className={`tab-pill ${filterTab === 'all' ? 'active' : ''}`}
              onClick={() => toggleFilter('all')}
            >
              全部 ({counts.all})
            </button>
            {counts.basket > 0 ? (
              <button
                className={`tab-pill ${filterTab === 'basket' ? 'active' : ''}`}
                onClick={() => toggleFilter('basket')}
              >
                已入投流篮 ({counts.basket})
              </button>
            ) : null}
            {counts.safe > 0 && counts.safe < counts.all ? (
              <button
                className={`tab-pill ${filterTab === 'safe' ? 'active' : ''}`}
                onClick={() => toggleFilter('safe')}
              >
                0 敏感词 ({counts.safe})
              </button>
            ) : null}
            {counts.fission > 0 ? (
              <button
                className={`tab-pill ${filterTab === 'fission' ? 'active' : ''}`}
                onClick={() => toggleFilter('fission')}
              >
                裂变变体 ({counts.fission})
              </button>
            ) : null}
            {trashedCount > 0 ? (
              <button
                className="tab-pill"
                onClick={() => toggleFilter('trash')}
              >
                回收站 ({trashedCount})
              </button>
            ) : null}
          </div>

          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <div style={{ position: 'relative' }}>
              <Search size={13} style={{ position: 'absolute', left: 9, top: 10, color: '#9ca3af' }} />
              <input
                className="field-input"
                style={{ paddingLeft: 28, width: 175, paddingTop: 6, paddingBottom: 6 }}
                placeholder="搜标题或卖点..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <SlidingPills
              variant="dim"
              value={sortMode.startsWith('score') ? 'score' : sortMode.startsWith('dur') ? 'dur' : 'newest'}
              onChange={(v) => {
                if (v === 'newest') setSortMode('newest');
                else if (v === 'score') toggleScoreSort();
                else toggleDurSort();
              }}
              options={[
                { value: 'newest', label: '最新' },
                { value: 'score', label: `评分 ${sortMode === 'score_asc' ? '↑' : '↓'}` },
                { value: 'dur', label: `时长 ${sortMode === 'dur_asc' ? '↑' : '↓'}` },
              ]}
            />
          </div>
        </div>
      ) : null}

      {selectedIds.length > 0 && !isTrashView ? (
        <div className="batch-bar">
          <span style={{ fontWeight: 600, color: 'var(--gold-ink)' }}>已选 {selectedIds.length} 条</span>
          <button className="btn" onClick={() => setSelectedIds([])}>
            取消选择
          </button>
          <button
            className="btn"
            onClick={async () => {
              await onBatchStatus(selectedIds, 'basket');
              setSelectedIds([]);
            }}
          >
            <Star size={14} style={{ color: 'var(--gold-ink)' }} />
            <span>加入投流篮</span>
          </button>
          <button
            className="btn"
            onClick={async () => {
              await onBatchStatus(selectedIds, 'pending');
              setSelectedIds([]);
            }}
          >
            <span>移出投流篮</span>
          </button>
          <button
            className="btn btn-danger-soft"
            style={{ marginLeft: 'auto' }}
            onClick={async () => {
              await onBatchDelete(selectedIds);
              setSelectedIds([]);
            }}
          >
            <Trash2 size={14} />
            <span>移入回收站 ({selectedIds.length})</span>
          </button>
        </div>
      ) : null}

      {filteredClips.length === 0 ? (
        <div className="panel-card clip-meta" style={{ textAlign: 'center', padding: 48 }}>
          <div>{isTrashView ? '回收站为空' : '当前条件下暂无成片'}</div>
          {!isTrashView && clips.length === 0 ? (
            <button className="btn btn-gold" style={{ marginTop: 14 }} onClick={onPickUpload}>
              <Upload size={14} />
              <span>导入一段直播录屏开始切片</span>
            </button>
          ) : null}
        </div>
      ) : viewMode === 'gallery' || isTrashView ? (
        <div ref={gridRef} className="clips-grid">
          {filteredClips.map((clip) => (
            <ClipCard
              key={clip.id}
              clip={clip}
              product={products.find((p) => p.id === clip.product_id)}
              selected={selectedIds.includes(clip.id)}
              isTrashView={isTrashView}
              onToggleSelect={toggleSelect}
              onEdit={onEdit}
              onFission={onFission}
              onToggleBasket={onToggleBasket}
              onExportJianying={onExportJianying}
              onFixRisk={onFixRisk}
              onDelete={onDeleteClip}
              onRestore={onRestoreOne}
              onPurge={onPurgeOne}
              fissionLoading={fissioningId === clip.id}
              jianyingLoading={jianyingClipId === clip.id}
            />
          ))}
        </div>
      ) : (
        <div className="panel-card" style={{ padding: 0, overflowX: 'auto' }}>
          <table className="clips-table">
            <thead>
              <tr>
                <th style={{ width: 38 }}>
                  <input
                    type="checkbox"
                    checked={
                      filteredClips.length > 0 && selectedIds.length === filteredClips.length
                    }
                    onChange={(e) =>
                      setSelectedIds(e.target.checked ? filteredClips.map((c) => c.id) : [])
                    }
                  />
                </th>
                <th style={{ width: 64 }}>预览</th>
                <th>标题 / 前3秒 / 卖点</th>
                <th style={{ width: 100 }}>商品款号</th>
                <th
                  className={`sortable-th ${sortMode.startsWith('dur') ? 'active' : ''}`}
                  style={{ width: 118 }}
                  onClick={toggleDurSort}
                >
                  时长 {sortMode === 'dur_asc' ? '↑' : sortMode === 'dur_desc' ? '↓' : '↕'}
                </th>
                <th
                  className={`sortable-th ${sortMode.startsWith('score') ? 'active' : ''}`}
                  style={{ width: 120 }}
                  onClick={toggleScoreSort}
                >
                  评分与合规 {sortMode === 'score_asc' ? '↑' : sortMode === 'score_desc' ? '↓' : '↕'}
                </th>
                <th style={{ width: 130 }}>投流篮</th>
                <th style={{ width: 220 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {filteredClips.map((clip) => {
                const prod = products.find((p) => p.id === clip.product_id);
                const hasRisk = Array.isArray(clip.risk_words) && clip.risk_words.length > 0;
                const inBasket = clip.review_status === 'basket';
                const durBadge = getDurBadge(clip.duration_sec);
                return (
                  <tr key={clip.id} className={selectedIds.includes(clip.id) ? 'is-selected' : ''}>
                    <td>
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(clip.id)}
                        onChange={() => toggleSelect(clip.id)}
                      />
                    </td>
                    <td>
                      <button
                        className="list-thumb-btn"
                        onClick={() => setPreviewClip(clip)}
                        title="点击播放预览"
                      >
                        <img src={clip.poster_url} alt={clip.title} />
                        <span className="list-thumb-play">
                          <Play size={12} fill="#fff" />
                        </span>
                      </button>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>{clip.title}</div>
                      <div style={{ fontSize: 12, color: 'var(--gold-ink)', marginTop: 2 }}>
                        前3秒：{clip.hook_text}
                      </div>
                      <div className="clip-meta" style={{ marginTop: 2 }}>
                        {clip.selling_angle}
                      </div>
                    </td>
                    <td>{prod ? <span className="spu-tag">{prod.spu_code}</span> : '-'}</td>
                    <td>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>
                        {Math.round(clip.duration_sec)}s
                      </div>
                      <span className={`badge ${durBadge.cls}`} style={{ marginTop: 3, display: 'inline-block' }}>
                        {durBadge.label}
                      </span>
                    </td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                        <span className="badge badge-score">{clip.score} 分</span>
                        <span className={`badge ${hasRisk ? 'badge-risk' : 'badge-safe'}`}>
                          {hasRisk ? `敏感词:${clip.risk_words.join('、')}` : '合规'}
                        </span>
                      </div>
                    </td>
                    <td>
                      <button
                        className={`btn ${inBasket ? 'btn-basket-active' : ''}`}
                        onClick={() => onToggleBasket(clip)}
                      >
                        <Star size={13} fill={inBasket ? 'var(--gold-ink)' : 'none'} />
                        <span>{inBasket ? '已入投流篮' : '+ 加入投流篮'}</span>
                      </button>
                    </td>
                    <td>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        {hasRisk ? (
                          <button className="btn btn-danger-soft" onClick={() => onFixRisk(clip)} title="自动换合规词">
                            <ShieldAlert size={13} />
                          </button>
                        ) : null}
                        <button className="btn" onClick={() => onEdit(clip)} title="精修文案">
                          <SlidersHorizontal size={13} />
                        </button>
                        <button
                          className="btn btn-gold"
                          onClick={() => onFission(clip)}
                          disabled={fissioningId === clip.id}
                          title="裂变3条"
                        >
                          <Sparkles size={13} />
                        </button>
                        <button
                          className="btn"
                          onClick={() => onExportJianying(clip)}
                          disabled={jianyingClipId === clip.id || clip.status === 'rendering' || clip.status === 'pending'}
                          title="一键导入剪映"
                          aria-label="一键导入剪映"
                        >
                          {jianyingClipId === clip.id ? (
                            <Loader2 size={13} className="spin-icon" />
                          ) : (
                            <FileArchive size={13} />
                          )}
                        </button>
                        <a className="btn" href={clip.video_url} download={`${clip.title}.mp4`} title="下载">
                          <Download size={13} />
                        </a>
                        <button
                          className="btn"
                          onClick={() => void onDeleteClip(clip.id)}
                          title="移入回收站（可撤回）"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {previewPresence.rendered ? (
        <div
          className="preview-modal-backdrop"
          data-state={previewPresence.state}
          onClick={() => setPreviewClip(null)}
        >
          <div className="preview-modal-card" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <strong style={{ fontSize: 14 }}>{previewPresence.rendered.title}</strong>
              <button className="btn" onClick={() => setPreviewClip(null)}>
                <X size={15} />
              </button>
            </div>
            <video
              src={previewPresence.rendered.video_url}
              poster={previewPresence.rendered.poster_url}
              controls
              autoPlay
              playsInline
              style={{ width: '100%', aspectRatio: '9 / 16', borderRadius: 10, background: '#000' }}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
