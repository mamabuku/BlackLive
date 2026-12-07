import { useState } from 'react';
import { Check, CheckCheck, Copy, Download, EyeOff, FileArchive, Package, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import {
  deletePublishBatch,
  exportJianyingDraft,
  packQianchuanBundle,
  patchClip,
  regenClipTitles,
  type ClipItem,
  type HealthInfo,
  type ProductItem,
  type PublishBatchItem,
} from '../api/client';
import type { ToastItem } from '../components/ToastHost';

interface PublishCenterViewProps {
  basketClips: ClipItem[];
  products: ProductItem[];
  batches: PublishBatchItem[];
  health: HealthInfo | null;
  onRefreshClips: () => Promise<void>;
  onRefreshBatches: () => Promise<void>;
  onBatchBasket: () => Promise<void>;
  onGoClips: () => void;
  pushToast: (toast: Omit<ToastItem, 'id'>, ttlMs?: number) => void;
}

function triggerDownload(url: string, filename: string) {
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

export function PublishCenterView({
  basketClips,
  products,
  batches,
  health,
  onRefreshClips,
  onRefreshBatches,
  onBatchBasket,
  onGoClips,
  pushToast,
}: PublishCenterViewProps) {
  const [batchName, setBatchName] = useState('');
  const [packing, setPacking] = useState(false);
  const [busyClipId, setBusyClipId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [prevTitlesMap, setPrevTitlesMap] = useState<Record<string, string[]>>({});
  const [confirmBatchDelId, setConfirmBatchDelId] = useState<string | null>(null);

  const handlePack = async () => {
    setPacking(true);
    try {
      const res = await packQianchuanBundle({
        batch_name: batchName,
        clip_ids: basketClips.map((c) => c.id),
      });
      await onRefreshBatches();
      triggerDownload(res.zip_url, `${res.id}.zip`);
      pushToast({
        kind: 'success',
        message: `千川直投包「${res.name}」已打包完成（共 ${res.clip_count} 条）`,
      });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '打包千川直投包失败',
      });
    } finally {
      setPacking(false);
    }
  };

  const handleRegenTitles = async (clip: ClipItem) => {
    setBusyClipId(clip.id);
    try {
      setPrevTitlesMap((m) => ({ ...m, [clip.id]: clip.ad_titles || [] }));
      const res = await regenClipTitles(clip.id);
      await onRefreshClips();
      if (res.titles_mode === 'fallback' || !health?.llm_configured) {
        pushToast(
          {
            kind: 'info',
            message:
              '当前为本地免 Key 离线模式，标题来自本地规则模板（可在 WorkBuddy 免费改写，或在 .env 选填 Key 开启 AI 拟题）',
          },
          6500
        );
      } else {
        pushToast({ kind: 'success', message: `已为「${clip.title}」生成 5 组新千川标题` });
      }
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '重新生成标题失败',
      });
    } finally {
      setBusyClipId(null);
    }
  };

  const handleUndoTitles = async (clipId: string) => {
    const prev = prevTitlesMap[clipId];
    if (!prev) return;
    try {
      await patchClip(clipId, { ad_titles: prev });
      setPrevTitlesMap((m) => {
        const copy = { ...m };
        delete copy[clipId];
        return copy;
      });
      await onRefreshClips();
      pushToast({ kind: 'info', message: '已恢复上一组标题' });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '恢复上一组标题失败',
      });
    }
  };

  const handleJianyingExport = async (clipId: string) => {
    setBusyClipId(clipId);
    try {
      const res = await exportJianyingDraft(clipId);
      if (res.mode === 'local_imported') {
        pushToast(
          {
            kind: 'success',
            message: `已一键导入剪映草稿箱（${res.draft_name || clipId}），直接打开剪映 Pro 即可编辑`,
          },
          6500
        );
      } else {
        triggerDownload(res.zip_url, `${res.draft_name || `jianying_${clipId}`}.zip`);
        pushToast(
          {
            kind: 'info',
            message:
              res.message ||
              '未检测到本机剪映草稿目录，已自动下载草稿包：请解压导入剪映草稿目录，或直接拖入包内 .srt 字幕',
          },
          6500
        );
      }
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '导入剪映失败',
      });
    } finally {
      setBusyClipId(null);
    }
  };

  const handleRemoveFromBasket = async (clipId: string) => {
    try {
      await patchClip(clipId, { review_status: 'pending' });
      await onRefreshClips();
      pushToast({ kind: 'info', message: '已移出投流篮' });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '移出投流篮失败',
      });
    }
  };

  const handleDeleteBatch = async (batchId: string) => {
    try {
      await deletePublishBatch(batchId);
      await onRefreshBatches();
      pushToast({ kind: 'info', message: '已删除打包记录' });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '删除打包记录失败',
      });
    }
  };

  const handleCopy = (key: string, text: string, label: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1800);
    pushToast({ kind: 'success', message: `已复制${label}` }, 2200);
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">投流篮与打包</h1>
          <p className="page-subtitle">
            一键打包 1080×1920 竖屏成片与 5 组千川赛马标题，传进千川后台时开启「主页隐藏」即可不刷屏。
          </p>
        </div>
      </div>

      <div className="strategy-callout">
        <EyeOff size={16} style={{ flexShrink: 0, marginTop: 2 }} />
        <div>
          <strong>投流提示：</strong>
          把打包好的 MP4 直接传进巨量千川素材库，新建「短视频带货」计划时开启
          <strong>「在抖音主页隐藏」</strong>，广告流量与自然流量互不干扰。
        </div>
      </div>

      {basketClips.length === 0 ? (
        <div className="panel-card" style={{ textAlign: 'center', padding: 48 }}>
          <div style={{ fontSize: 15, fontWeight: 600 }}>投流篮里还没有成片</div>
          <div className="clip-meta" style={{ marginTop: 6 }}>
            可以让系统自动挑选高分合规成片，或回成片库手动勾选。
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 16 }}>
            <button className="btn btn-gold" onClick={() => void onBatchBasket()}>
              <CheckCheck size={15} />
              <span>一键挑高分好片入篮</span>
            </button>
            <button className="btn" onClick={onGoClips}>
              去成片库挑片
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="panel-card" style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
            <input
              className="field-input"
              style={{ maxWidth: 280 }}
              placeholder="批次命名（不填默认按日期命名）"
              value={batchName}
              onChange={(e) => setBatchName(e.target.value)}
            />
            <button className="btn btn-gold" onClick={handlePack} disabled={packing}>
              <Package size={15} />
              <span>
                {packing
                  ? '正在打包千川直投包...'
                  : `一键打包下载千川直投包 (.zip · ${basketClips.length}条)`}
              </span>
            </button>
            <span className="clip-meta">
              内含：规范命名 MP4 + Excel 直开《千川投放计划与标题表.csv》
            </span>
          </div>

          <div className="panel-card">
            <div className="panel-title">待打包成片（{basketClips.length} 条）</div>
            <div className="basket-list">
              {basketClips.map((clip) => {
                const prod = products.find((p) => p.id === clip.product_id);
                const titles = clip.ad_titles || [];
                const hasPrevTitles = Boolean(prevTitlesMap[clip.id]);
                const hasRisk = Array.isArray(clip.risk_words) && clip.risk_words.length > 0;
                return (
                  <div key={clip.id} className="basket-row">
                    <img src={clip.poster_url} alt={clip.title} className="basket-thumb" />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <strong style={{ fontSize: 14 }}>{clip.title}</strong>
                        {prod ? <span className="spu-tag">{prod.spu_code} · ¥{prod.price_rmb}</span> : null}
                        <span
                          className={`badge ${hasRisk ? 'badge-risk' : 'badge-safe'}`}
                          title={hasRisk ? `敏感词：${clip.risk_words.join('、')}` : '0 违禁词'}
                        >
                          {clip.score} 分 · {hasRisk ? '含违禁词' : '合规'}
                        </span>
                      </div>
                      <div className="clip-meta" style={{ marginTop: 4 }}>
                        卖点：{clip.selling_angle} · {Math.round(clip.duration_sec)}s
                      </div>

                      <div className="titles-box">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                          <span className="field-label" style={{ margin: 0 }}>千川赛马标题（点单条直接复制）</span>
                          <div style={{ display: 'flex', gap: 6 }}>
                            {hasPrevTitles ? (
                              <button className="btn" onClick={() => void handleUndoTitles(clip.id)}>
                                <RotateCcw size={12} />
                                <span>恢复上一组</span>
                              </button>
                            ) : null}
                            <button
                              className="btn"
                              onClick={() => void handleRegenTitles(clip)}
                              disabled={busyClipId === clip.id}
                            >
                              <RefreshCw size={12} />
                              <span>换一批标题</span>
                            </button>
                            <button
                              className="btn"
                              onClick={() => handleCopy(`all_${clip.id}`, titles.join('\n'), '全部 5 组标题')}
                            >
                              <Copy size={12} />
                              <span>复制全部</span>
                            </button>
                          </div>
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                          {titles.map((t, i) => {
                            const key = `${clip.id}_${i}`;
                            const copied = copiedKey === key;
                            return (
                              <button
                                key={i}
                                className="title-chip-btn"
                                onClick={() => handleCopy(key, t, '该条标题')}
                                title="点击复制"
                              >
                                <span>{t}</span>
                                <span style={{ color: copied ? '#22c55e' : '#9ca3af', fontSize: 11, flexShrink: 0 }}>
                                  {copied ? <Check size={12} /> : <Copy size={12} />}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                      <button
                        className="btn"
                        onClick={() => void handleJianyingExport(clip.id)}
                        disabled={busyClipId === clip.id}
                      >
                        <FileArchive size={14} />
                        <span>一键导入剪映</span>
                      </button>
                      <button
                        className="btn"
                        onClick={() => void handleRemoveFromBasket(clip.id)}
                      >
                        <Trash2 size={14} />
                        <span>移出投流篮</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </>
      )}

      {batches.length > 0 ? (
        <div className="panel-card">
          <div className="panel-title">历史打包记录（{batches.length}）</div>
          <div className="room-list">
            {batches.map((b) => {
              const isConfirm = confirmBatchDelId === b.id;
              return (
                <div key={b.id} className="room-row">
                  <div>
                    <strong style={{ fontSize: 14 }}>{b.name}</strong>
                    <div className="clip-meta" style={{ marginTop: 3 }}>
                      共 {b.clip_count} 条成片
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <a className="btn btn-gold" href={b.zip_url} download={`${b.id}.zip`}>
                      <Download size={14} />
                      <span>下载直投包</span>
                    </a>
                    <button
                      className={`btn ${isConfirm ? 'btn-danger-soft' : ''}`}
                      onClick={async () => {
                        if (!isConfirm) {
                          setConfirmBatchDelId(b.id);
                          window.setTimeout(() => setConfirmBatchDelId((cur) => (cur === b.id ? null : cur)), 3000);
                          return;
                        }
                        setConfirmBatchDelId(null);
                        await handleDeleteBatch(b.id);
                      }}
                    >
                      <Trash2 size={14} />
                      {isConfirm ? <span style={{ fontSize: 11 }}>确认?</span> : null}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
