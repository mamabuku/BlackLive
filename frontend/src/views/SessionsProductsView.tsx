import { useEffect, useMemo, useRef, useState } from 'react';
import { PackagePlus, Plus, Scissors, Search, Sparkles, Trash2, Upload } from 'lucide-react';
import { Collapse, TimelineScrubber } from '../motion/Primitives';
import {
  createProduct,
  deleteProduct,
  draftCutAdvisor,
  fetchSessionTranscript,
  manualCutClip,
  type ProductItem,
  type SessionItem,
  type TranscriptSegment,
} from '../api/client';
import type { ToastItem } from '../components/ToastHost';

function fmtSec(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

interface SessionsProductsViewProps {
  sessions: SessionItem[];
  activeSessionId: string;
  onSelectSession: (id: string) => void;
  products: ProductItem[];
  onRefreshProducts: () => Promise<void>;
  onGoMonitor?: () => void;
  onCutCreated: (title: string) => Promise<void>;
  pushToast: (toast: Omit<ToastItem, 'id'>, ttlMs?: number) => void;
}

export function SessionsProductsView({
  sessions,
  activeSessionId,
  onSelectSession,
  products,
  onRefreshProducts,
  onGoMonitor,
  onCutCreated,
  pushToast,
}: SessionsProductsViewProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [query, setQuery] = useState('');
  const [cutStart, setCutStart] = useState(40);
  const [cutEnd, setCutEnd] = useState(72);
  const [cutTitle, setCutTitle] = useState('');
  const [cutHook, setCutHook] = useState('');
  const [cutBadge, setCutBadge] = useState('源头品质实拍');
  const [cutSpu, setCutSpu] = useState('');
  const [cutting, setCutting] = useState(false);
  const [drafting, setDrafting] = useState(false);

  const [showAddProd, setShowAddProd] = useState(false);
  const [spuCode, setSpuCode] = useState('');
  const [prodName, setProdName] = useState('');
  const [price, setPrice] = useState('699');
  const [sellingPoints, setSellingPoints] = useState('');
  const [confirmProdId, setConfirmProdId] = useState<string | null>(null);

  useEffect(() => {
    if (!activeSessionId) return;
    void fetchSessionTranscript(activeSessionId)
      .then(setSegments)
      .catch(() => setSegments([]));
  }, [activeSessionId]);

  const activeSession = sessions.find((s) => s.id === activeSessionId);

  const filteredSegs = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return segments.slice(0, 120);
    return segments.filter((s) => s.text.toLowerCase().includes(q));
  }, [segments, query]);

  const handleSeek = (sec: number) => {
    if (videoRef.current) {
      videoRef.current.currentTime = sec;
      void videoRef.current.play().catch(() => {});
    }
  };

  const handleGeminiDraft = async () => {
    if (!activeSessionId) return;
    setDrafting(true);
    try {
      const res = await draftCutAdvisor({
        session_id: activeSessionId,
        start_sec: cutStart,
        end_sec: cutEnd,
      });
      setCutTitle(res.title);
      setCutHook(res.hook_text);
      setCutBadge(res.badge_text);
      if (res.product_id) setCutSpu(res.product_id);
      pushToast({ kind: 'info', message: `拟题思路：${res.reason}` });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '自动拟标题失败',
      });
    } finally {
      setDrafting(false);
    }
  };

  const handleManualCut = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeSessionId) return;
    setCutting(true);
    try {
      const created = await manualCutClip(activeSessionId, {
        start_sec: cutStart,
        end_sec: cutEnd,
        title: cutTitle.trim(),
        hook_text: cutHook.trim(),
        badge_text: cutBadge.trim() || '源头品质实拍',
        product_id: cutSpu,
      });
      setCutTitle('');
      setCutHook('');
      await onCutCreated(created.title);
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '切出成片失败',
      });
    } finally {
      setCutting(false);
    }
  };

  const handleAddProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prodName.trim()) return;
    try {
      await createProduct({
        spu_code: spuCode.trim(),
        name: prodName.trim(),
        price_rmb: Number(price) || 699,
        category: '',
        selling_points: sellingPoints.trim(),
      });
      setSpuCode('');
      setProdName('');
      setSellingPoints('');
      setShowAddProd(false);
      await onRefreshProducts();
      pushToast({ kind: 'success', message: '已添加商品到卖点库' });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '添加商品失败',
      });
    }
  };

  const handleDeleteProduct = async (p: ProductItem) => {
    if (confirmProdId !== p.id) {
      setConfirmProdId(p.id);
      window.setTimeout(() => setConfirmProdId((cur) => (cur === p.id ? null : cur)), 3000);
      return;
    }
    setConfirmProdId(null);
    try {
      await deleteProduct(p.id);
      await onRefreshProducts();
      pushToast({
        kind: 'info',
        message: `已移除商品「${p.name}」`,
        actionLabel: '撤回',
        onAction: async () => {
          try {
            await createProduct({
              spu_code: p.spu_code,
              name: p.name,
              price_rmb: p.price_rmb,
              category: p.category,
              selling_points: p.selling_points,
            });
            await onRefreshProducts();
          } catch (err) {
            pushToast({
              kind: 'error',
              message: err instanceof Error ? err.message : '撤回移除商品失败',
            });
          }
        },
      });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '删除商品失败',
      });
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">原片找片段</h1>
          <p className="page-subtitle">
            搜关键词定位原片精彩口播，点一下自动选好区间；标题不填也会根据口播自动拟定。
          </p>
        </div>
      </div>

      <div className="panel-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div className="panel-title" style={{ marginBottom: 0 }}>
            <PackagePlus size={16} style={{ color: 'var(--gold-ink)' }} />
            <span>我的商品卖点库（{products.length} 款）</span>
          </div>
          <button className="btn" onClick={() => setShowAddProd((v) => !v)}>
            <Plus size={14} />
            <span>{showAddProd ? '收起' : '添加新商品'}</span>
          </button>
        </div>

        <div className="products-grid">
          {products.map((p) => {
            const isConfirm = confirmProdId === p.id;
            return (
              <div key={p.id} className="product-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span className="spu-tag">{p.spu_code}</span>
                  <span style={{ color: 'var(--gold-ink)', fontWeight: 700, fontSize: 14 }}>¥{p.price_rmb}</span>
                </div>
                <div style={{ fontWeight: 600, fontSize: 14, marginTop: 6 }}>{p.name}</div>
                <div className="clip-meta" style={{ marginTop: 4, flex: 1 }}>
                  {p.selling_points || p.category}
                </div>
                <button
                  className={`btn ${isConfirm ? 'btn-danger-soft' : ''}`}
                  style={{ alignSelf: 'flex-end', marginTop: 8 }}
                  onClick={() => void handleDeleteProduct(p)}
                >
                  <Trash2 size={13} />
                  {isConfirm ? <span style={{ fontSize: 11 }}>确认删除?</span> : null}
                </button>
              </div>
            );
          })}
        </div>

        <Collapse open={showAddProd}>
          <form onSubmit={handleAddProduct} className="inline-add-form" style={{ paddingTop: 4 }}>
            <input
              className="field-input"
              placeholder="商品名称（必填）"
              value={prodName}
              onChange={(e) => setProdName(e.target.value)}
            />
            <input
              className="field-input"
              placeholder="到手价"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              style={{ maxWidth: 96 }}
            />
            <input
              className="field-input"
              placeholder="货号（选填，不填自动编号）"
              value={spuCode}
              onChange={(e) => setSpuCode(e.target.value)}
              style={{ maxWidth: 180 }}
            />
            <input
              className="field-input"
              placeholder="核心卖点（材质参数/功能亮点/优惠）"
              value={sellingPoints}
              onChange={(e) => setSellingPoints(e.target.value)}
            />
            <button type="submit" className="btn btn-gold">
              保存商品
            </button>
          </form>
        </Collapse>
      </div>

      {sessions.length === 0 ? (
        <div className="panel-card" style={{ textAlign: 'center', padding: 48 }}>
          <div style={{ fontSize: 15, fontWeight: 600 }}>暂无已导入场次</div>
          <div className="clip-meta" style={{ marginTop: 6 }}>
            去「导入与跟播」上传直播录屏或开启自动跟播，导入后即可在这里检索口播并精切片段。
          </div>
          {onGoMonitor ? (
            <button className="btn btn-gold" style={{ marginTop: 16 }} onClick={onGoMonitor}>
              <Upload size={14} />
              <span>去导入与跟播上传录屏</span>
            </button>
          ) : null}
        </div>
      ) : (
        <div className="two-col-grid">
          <div className="panel-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
              <div className="panel-title" style={{ marginBottom: 0 }}>
                场次原片回看
              </div>
              <select
                className="session-select"
                value={activeSessionId}
                onChange={(e) => onSelectSession(e.target.value)}
              >
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            </div>
            {activeSession?.source_url ? (
              <video
                ref={videoRef}
                src={activeSession.source_url}
                controls
                playsInline
                preload="metadata"
                style={{
                  width: '100%',
                  maxHeight: 400,
                  borderRadius: 10,
                  background: '#000',
                  marginTop: 12,
                }}
              />
            ) : null}

            <form onSubmit={handleManualCut} className="form-stack" style={{ marginTop: 14 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div className="panel-title" style={{ fontSize: 13, marginBottom: 0 }}>
                  <Scissors size={14} style={{ color: 'var(--gold-ink)' }} />
                  <span>
                    已选区间：{fmtSec(cutStart)} – {fmtSec(cutEnd)}（{Math.max(0, Math.round(cutEnd - cutStart))} 秒）
                  </span>
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: '4px 10px', fontSize: 12 }}
                  onClick={() => void handleGeminiDraft()}
                  disabled={drafting}
                >
                  <Sparkles size={12} style={{ color: 'var(--gold-ink)' }} />
                  <span>{drafting ? '拟题中...' : '✨ 自动拟标题'}</span>
                </button>
              </div>

              <TimelineScrubber
                duration={activeSession?.duration_sec || 300}
                start={cutStart}
                end={cutEnd}
                onChange={(s, e) => {
                  setCutStart(s);
                  setCutEnd(e);
                }}
                onPreviewSeek={(t) => {
                  if (videoRef.current) videoRef.current.currentTime = t;
                }}
              />

              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <button
                  type="button"
                  className="btn"
                  style={{ fontSize: 12, padding: '4px 9px' }}
                  onClick={() => setCutStart(Math.max(0, cutStart - 5))}
                >
                  起点 -5s
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ fontSize: 12, padding: '4px 9px' }}
                  onClick={() => {
                    const t = Math.floor(videoRef.current?.currentTime || 0);
                    setCutStart(t);
                    if (cutEnd <= t + 5) setCutEnd(t + 30);
                  }}
                >
                  取当前画面为起点
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ fontSize: 12, padding: '4px 9px' }}
                  onClick={() => setCutEnd(cutEnd + 5)}
                >
                  终点 +5s
                </button>
                <select
                  className="field-input"
                  style={{ maxWidth: 160, marginLeft: 'auto', padding: '5px 8px' }}
                  value={cutSpu}
                  onChange={(e) => setCutSpu(e.target.value)}
                >
                  <option value="">自动匹配商品</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.spu_code} · {p.name.slice(0, 10)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-row-2">
                <input
                  className="field-input"
                  placeholder="切片标题（留空自动拟定）"
                  value={cutTitle}
                  onChange={(e) => setCutTitle(e.target.value)}
                />
                <input
                  className="field-input"
                  placeholder="前3秒大字 Hook（留空自动生成）"
                  value={cutHook}
                  onChange={(e) => setCutHook(e.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-gold" disabled={cutting}>
                {cutting ? '正在提交后台切出...' : '一键切出高清成片'}
              </button>
            </form>
          </div>

          <div className="panel-card" style={{ display: 'flex', flexDirection: 'column', maxHeight: 680 }}>
            <div className="panel-title">全文转写检索（点击单句跳转并自动选中区间）</div>
            <div style={{ position: 'relative', marginBottom: 10 }}>
              <Search
                size={14}
                style={{ position: 'absolute', left: 10, top: 10, color: '#9ca3af' }}
              />
              <input
                className="field-input"
                style={{ paddingLeft: 32 }}
                placeholder="搜卖点词，例如：316L、实测、质保、补贴价..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <div className="transcript-scroll">
              {filteredSegs.length === 0 ? (
                <div className="clip-meta">暂无匹配转写句子</div>
              ) : (
                filteredSegs.map((seg) => (
                  <button
                    key={seg.id}
                    className="transcript-line"
                    onClick={() => {
                      handleSeek(seg.start);
                      setCutStart(Math.floor(seg.start));
                      setCutEnd(Math.ceil(seg.end) + 25);
                    }}
                  >
                    <span className="transcript-time">{fmtSec(seg.start)}</span>
                    <span style={{ textAlign: 'left', flex: 1 }}>{seg.text}</span>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
