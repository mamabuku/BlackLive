import { useState } from 'react';
import {
  Download,
  FileArchive,
  Loader2,
  RotateCcw,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Star,
  Trash2,
} from 'lucide-react';
import type { ClipItem, ProductItem } from '../api/client';

const VISION_LABELS: Record<string, string> = {
  single_face_ready: '单人正脸',
  multi_person: '多人同框',
  product_closeup: '商品特写',
  blocked: '画面异常',
};

function formatClock(sec: number): string {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

interface ClipCardProps {
  clip: ClipItem;
  product?: ProductItem;
  selected: boolean;
  isTrashView?: boolean;
  onToggleSelect: (id: string) => void;
  onEdit: (clip: ClipItem) => void;
  onFission: (clip: ClipItem) => void;
  onToggleBasket: (clip: ClipItem) => void;
  onExportJianying: (clip: ClipItem) => void;
  onFixRisk: (clip: ClipItem) => void;
  onDelete: (clipId: string) => Promise<void>;
  onRestore?: (clipId: string) => Promise<void>;
  onPurge?: (clipId: string) => Promise<void>;
  fissionLoading: boolean;
  jianyingLoading: boolean;
}

export function ClipCard({
  clip,
  product,
  selected,
  isTrashView = false,
  onToggleSelect,
  onEdit,
  onFission,
  onToggleBasket,
  onExportJianying,
  onFixRisk,
  onDelete,
  onRestore,
  onPurge,
  fissionLoading,
  jianyingLoading,
}: ClipCardProps) {
  const [confirmPurge, setConfirmPurge] = useState(false);
  const hasRisk = Array.isArray(clip.risk_words) && clip.risk_words.length > 0;
  const isRendering = clip.status === 'rendering' || clip.status === 'pending';
  const inBasket = clip.review_status === 'basket';
  const visionLabel = VISION_LABELS[clip.vision_mode] || clip.vision_mode;

  const sd = clip.score_detail;
  const scoreTip = sd
    ? `前3秒 ${sd.hook_3s} · 卖点 ${sd.proof} · 真人感 ${sd.human_feel} · 转化 ${sd.cta_clarity} | ${sd.stage_hint} · ${sd.bottleneck}`
    : [
        clip.duration_sec >= 30 && clip.duration_sec <= 52 ? '时长黄金带' : `${Math.round(clip.duration_sec)}s`,
        hasRisk ? `含敏感词(${clip.risk_words.join('、')})` : '0 敏感词',
        clip.selling_angle || '核心卖点',
      ].join(' · ');

  return (
    <article
      data-flip-id={clip.id}
      className={`clip-card ${inBasket ? 'in-basket' : ''} ${selected ? 'is-selected' : ''}`}
    >
      <div className="clip-video-wrap">
        <video
          key={clip.video_url}
          src={clip.video_url}
          poster={clip.poster_url}
          controls
          playsInline
          preload="metadata"
          onPlay={(e) => {
            const current = e.currentTarget;
            document.querySelectorAll('video').forEach((v) => {
              if (v !== current && !v.paused) {
                v.pause();
              }
            });
          }}
        />
        <div className="clip-badges">
          {!isTrashView ? (
            <label className="clip-select-box" title="勾选用于批量操作">
              <input
                type="checkbox"
                checked={selected}
                onChange={() => onToggleSelect(clip.id)}
              />
            </label>
          ) : null}
          <span className="badge badge-score" title={scoreTip}>
            {clip.score} 分
          </span>
          <span className={`badge ${hasRisk ? 'badge-risk' : 'badge-safe'}`}>
            {hasRisk ? `敏感词: ${clip.risk_words.join('、')}` : '合规'}
          </span>
          {visionLabel ? <span className="badge badge-vision">{visionLabel}</span> : null}
          {clip.parent_clip_id ? <span className="badge badge-fission">裂变变体</span> : null}
        </div>

        {isRendering ? (
          <div className="clip-rendering-mask">
            <Loader2 size={24} className="spin-icon" />
            <span>正在生成高清成片...</span>
          </div>
        ) : null}
      </div>

      <div className="clip-body">
        <div className="clip-title-row">
          <div className="clip-title">{clip.title}</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            {product ? <span className="spu-tag">{product.spu_code}</span> : null}
            {!isTrashView ? (
              <button
                className="toast-close"
                onClick={() => void onDelete(clip.id)}
                title="移入回收站（可撤回）"
                aria-label="移入回收站"
              >
                <Trash2 size={13} />
              </button>
            ) : null}
          </div>
        </div>

        {clip.hook_text ? <div className="clip-hook">前3秒：{clip.hook_text}</div> : null}

        <div className="clip-meta">
          {formatClock(clip.start_sec)}-{formatClock(clip.end_sec)}（{Math.round(clip.duration_sec)}s） ·{' '}
          {clip.selling_angle || '高光转化片段'}
        </div>

        {isTrashView ? (
          <div style={{ display: 'flex', gap: 8, marginTop: 'auto', paddingTop: 6 }}>
            <button
              className="btn btn-gold"
              style={{ flex: 1 }}
              onClick={() => void onRestore?.(clip.id)}
            >
              <RotateCcw size={14} />
              <span>恢复</span>
            </button>
            <button
              className="btn btn-danger-soft"
              onClick={() => {
                if (!confirmPurge) {
                  setConfirmPurge(true);
                  window.setTimeout(() => setConfirmPurge(false), 3000);
                  return;
                }
                void onPurge?.(clip.id);
              }}
            >
              <Trash2 size={14} />
              <span>{confirmPurge ? '再点彻底删除' : '彻底删除'}</span>
            </button>
          </div>
        ) : (
          <>
            {hasRisk ? (
              <button
                className="btn btn-danger-soft"
                style={{ width: '100%' }}
                onClick={() => onFixRisk(clip)}
                disabled={isRendering}
              >
                <ShieldAlert size={14} />
                <span>自动换合规词</span>
              </button>
            ) : null}

            <div className="clip-actions-top" style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 6 }}>
              <button
                className={`btn ${inBasket ? 'btn-basket-active' : ''}`}
                style={{ width: '100%' }}
                onClick={() => onToggleBasket(clip)}
                disabled={isRendering}
              >
                <Star className="star-pop" size={14} fill={inBasket ? 'currentColor' : 'none'} />
                <span>{inBasket ? '已入投流篮' : '+ 加入投流篮'}</span>
              </button>
              <button
                className="btn"
                onClick={() => onExportJianying(clip)}
                disabled={jianyingLoading || isRendering}
                title="一键导入剪映草稿箱（未装剪映自动下载草稿包与 .srt）"
                aria-label="一键导入剪映"
              >
                {jianyingLoading ? (
                  <Loader2 size={14} className="spin-icon" />
                ) : (
                  <FileArchive size={14} />
                )}
                <span>{jianyingLoading ? '导入中' : '导剪映'}</span>
              </button>
            </div>

            <div className="clip-actions">
              <button className="btn" onClick={() => onEdit(clip)} disabled={isRendering}>
                <SlidersHorizontal size={14} />
                <span>精修文案</span>
              </button>
              <button
                className="btn btn-gold"
                onClick={() => onFission(clip)}
                disabled={fissionLoading || isRendering}
              >
                <Sparkles size={14} />
                <span>{fissionLoading ? '裂变中' : '裂变3条'}</span>
              </button>
              <a
                className="btn"
                href={clip.video_url}
                download={`${clip.title || clip.id}.mp4`}
                title="下载成片 MP4"
              >
                <Download size={14} />
              </a>
            </div>
          </>
        )}
      </div>
    </article>
  );
}
