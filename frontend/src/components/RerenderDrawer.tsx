import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Loader2, RotateCcw, Sparkles, X } from 'lucide-react';
import {
  polishClipAdvisor,
  type CaptionItem,
  type ClipItem,
  type HealthInfo,
  type LexiconItem,
} from '../api/client';
import type { ToastItem } from './ToastHost';
import { usePresence, useSheetDrag } from '../motion/hooks';
import { Collapse } from '../motion/Primitives';

const QIANCHUAN_RISK_WORDS = [
  '全网最低',
  '史上最低',
  '全网首发',
  '销量第一',
  '假一赔十',
  '秒杀全网',
  '史无前例',
  '绝无仅有',
  '永不褪色',
  '永不起球',
  '零瑕疵',
  '国家级',
  '百分百',
  '100%',
  '第一',
  '唯一',
  '顶级',
  '极致',
  '绝对',
  '永久',
  '根治',
  '特效',
  '独家',
  '必买',
  '最',
];

const SAFE_REPLACE: [string, string][] = [
  ['全网最低', '源头直降'],
  ['史上最低', '少见好价'],
  ['全网首发', '新品首发'],
  ['销量第一', '热卖爆款'],
  ['假一赔十', '品质保障'],
  ['秒杀全网', '限时补贴'],
  ['史无前例', '少见重工'],
  ['绝无仅有', '少见好款'],
  ['永不褪色', '固色耐洗'],
  ['永不起球', '不易起球'],
  ['零瑕疵', '严选品控'],
  ['国家级', '高标准'],
  ['百分百', '纯'],
  ['100%', '纯'],
  ['第一', '头排'],
  ['唯一', '难得'],
  ['顶级', '高定'],
  ['极致', '细腻'],
  ['绝对', '真正'],
  ['永久', '耐穿'],
  ['根治', '改善'],
  ['特效', '实测'],
  ['独家', '专享'],
  ['必买', '闭眼入'],
  ['最', '超'],
];

function sanitizeText(s: string, customRiskEntries: LexiconItem[]): string {
  let out = s;
  for (const [bad, good] of SAFE_REPLACE) {
    out = out.split(bad).join(good);
  }
  const sortedCustom = [...customRiskEntries]
    .filter((item) => item.kind === 'risk_word' && item.source_term.trim())
    .sort((a, b) => b.source_term.length - a.source_term.length);
  for (const item of sortedCustom) {
    out = out.split(item.source_term.trim()).join((item.target_term || '').trim());
  }
  return out;
}

function getStartSec(cap: CaptionItem): number {
  if (typeof cap.start_sec === 'number' && Number.isFinite(cap.start_sec)) return cap.start_sec;
  if (typeof cap.startFrame === 'number' && Number.isFinite(cap.startFrame)) return cap.startFrame / 30;
  return 0;
}

function getEndSec(cap: CaptionItem): number {
  if (typeof cap.end_sec === 'number' && Number.isFinite(cap.end_sec)) return cap.end_sec;
  if (typeof cap.endFrame === 'number' && Number.isFinite(cap.endFrame)) return cap.endFrame / 30;
  return 0;
}

interface RerenderDrawerProps {
  clip: ClipItem | null;
  health: HealthInfo | null;
  lexicon: LexiconItem[];
  onClose: () => void;
  onSubmit: (
    clipId: string,
    payload: {
      hook_text: string;
      badge_text: string;
      cta_text: string;
      captions: CaptionItem[];
      mirror_horizontal: boolean;
    }
  ) => Promise<void>;
  onUndoRerender?: (clipId: string) => Promise<void>;
  pushToast: (toast: Omit<ToastItem, 'id'>, ttlMs?: number) => void;
}

export function RerenderDrawer({
  clip,
  health,
  lexicon,
  onClose,
  onSubmit,
  onUndoRerender,
  pushToast,
}: RerenderDrawerProps) {
  const [hookText, setHookText] = useState('');
  const [badgeText, setBadgeText] = useState('');
  const [ctaText, setCtaText] = useState('');
  const [captions, setCaptions] = useState<CaptionItem[]>([]);
  const [mirrorHorizontal, setMirrorHorizontal] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const [advising, setAdvising] = useState(false);
  const [advisorReason, setAdvisorReason] = useState<string | null>(null);
  const [flashKey, setFlashKey] = useState(0);
  const [copySnapshot, setCopySnapshot] = useState<{
    hook: string;
    badge: string;
    cta: string;
    captions?: CaptionItem[];
  } | null>(null);

  const presence = usePresence(clip, 240);
  const activeClip = presence.rendered;
  const panelRef = useRef<HTMLDivElement>(null);
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth <= 768 : false
  );
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 768px)');
    const onChange = () => setIsMobile(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  const dragHandlers = useSheetDrag(panelRef, onClose, isMobile ? 'y' : 'x');

  useEffect(() => {
    if (!clip) return;
    setHookText(clip.hook_text || '');
    setBadgeText(clip.badge_text || '');
    setCtaText(clip.cta_text || '');
    setCaptions(Array.isArray(clip.captions) ? clip.captions : []);
    setMirrorHorizontal(Boolean(clip.mirror_horizontal));
    setAdvisorReason(null);
    setCopySnapshot(null);
  }, [clip]);

  useEffect(() => {
    if (!clip) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [clip, onClose]);

  const customRiskItems = useMemo(
    () => lexicon.filter((item) => item.kind === 'risk_word' && item.source_term.trim().length > 0),
    [lexicon]
  );

  const detectedRisks = useMemo(() => {
    const joined = [hookText, badgeText, ctaText, ...captions.map((c) => c.text || '')].join(' ');
    const allRiskWords = Array.from(
      new Set([...QIANCHUAN_RISK_WORDS, ...customRiskItems.map((item) => item.source_term.trim())])
    );
    return allRiskWords.filter((w) => joined.includes(w));
  }, [hookText, badgeText, ctaText, captions, customRiskItems]);

  if (!activeClip) return null;

  const handleAdvisor = async (angle: 'auto' | 'pain' | 'price' | 'proof') => {
    setAdvising(true);
    try {
      setCopySnapshot({ hook: hookText, badge: badgeText, cta: ctaText });
      const res = await polishClipAdvisor({
        clip_id: activeClip.id,
        angle,
        current_hook: hookText,
        current_badge: badgeText,
        current_cta: ctaText,
      });
      setHookText(res.hook_text);
      setBadgeText(res.badge_text);
      setCtaText(res.cta_text);
      const isFallback = res.mode === 'fallback' || res.model === 'fallback';
      if (isFallback) {
        const honestMsg =
          '当前为本地免 Key 模式（已执行违禁词清洗；想做深度 AI 改写可在 WorkBuddy 中直接免费改写，或在 .env 选填 Key）';
        setAdvisorReason(honestMsg);
        pushToast({ kind: 'info', message: honestMsg }, 6500);
      } else {
        setAdvisorReason(res.reason);
      }
      setFlashKey((k) => k + 1);
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '文案改写失败，请稍后重试',
      });
    } finally {
      setAdvising(false);
    }
  };

  const handleInlineFixRisk = () => {
    setCopySnapshot({ hook: hookText, badge: badgeText, cta: ctaText, captions });
    setHookText(sanitizeText(hookText, customRiskItems));
    setBadgeText(sanitizeText(badgeText, customRiskItems));
    setCtaText(sanitizeText(ctaText, customRiskItems));
    setCaptions(captions.map((c) => ({ ...c, text: sanitizeText(c.text || '', customRiskItems) })));
    setAdvisorReason('已自动替换为千川安全表达（含自定义违禁词库），可随时点右侧撤回');
  };

  const handleUndoCopy = () => {
    if (!copySnapshot) return;
    setHookText(copySnapshot.hook);
    setBadgeText(copySnapshot.badge);
    setCtaText(copySnapshot.cta);
    if (copySnapshot.captions) setCaptions(copySnapshot.captions);
    setCopySnapshot(null);
    setAdvisorReason(null);
  };

  const handleSave = async () => {
    setSubmitting(true);
    try {
      await onSubmit(activeClip.id, {
        hook_text: hookText,
        badge_text: badgeText,
        cta_text: ctaText,
        captions,
        mirror_horizontal: mirrorHorizontal,
      });
      onClose();
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '提交重新生成成片失败',
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="drawer-backdrop" data-state={presence.state} onClick={onClose}>
      <div ref={panelRef} className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-drag-handle" {...dragHandlers} />
        <div className="drawer-header" {...dragHandlers}>
          <span>精修文案与字幕 — {activeClip.title}</span>
          <button className="btn" onClick={onClose} aria-label="关闭抽屉">
            <X size={15} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="advisor-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontWeight: 600, fontSize: 13, color: 'var(--gold-ink)', display: 'flex', alignItems: 'center', gap: 6 }}>
                <Sparkles size={14} />
                <span>一键帮改文案</span>
              </span>
              {copySnapshot ? (
                <button className="btn" style={{ padding: '4px 10px', fontSize: 12 }} onClick={handleUndoCopy}>
                  <RotateCcw size={12} />
                  <span>撤回刚改的文案</span>
                </button>
              ) : null}
            </div>
            <div className="advisor-pills">
              {(
                [
                  ['auto', '智能优化'],
                  ['pain', '痛点反差'],
                  ['price', '专柜比价'],
                  ['proof', '参数实测'],
                ] as const
              ).map(([angle, label]) => (
                <button
                  key={angle}
                  className="btn"
                  style={{ padding: '5px 10px', fontSize: 12 }}
                  disabled={advising}
                  onClick={() => void handleAdvisor(angle)}
                >
                  {advising ? <Loader2 size={12} className="spin-icon" /> : null}
                  <span>{label}</span>
                </button>
              ))}
            </div>
            {!health?.llm_configured ? (
              <div className="clip-meta" style={{ fontSize: 11 }}>
                当前为本地免 Key 模式：点击上方按钮将执行违禁词清洗；如需深度 AI 改写，可在 WorkBuddy 免费改写或在 <code>.env</code> 选填 Key。
              </div>
            ) : null}
            <Collapse open={Boolean(advisorReason)}>
              <div style={{ fontSize: 12, color: 'var(--gold-callout-text)', paddingTop: 2 }}>
                💡 {advisorReason}
              </div>
            </Collapse>
            {activeClip.score_detail ? (
              <div className="score-diag-strip">
                <div className="score-diag-pills">
                  <span className={`score-diag-pill ${activeClip.score_detail.hook_3s <= 6 ? 'is-weak' : ''}`}>
                    前3秒 {activeClip.score_detail.hook_3s}
                  </span>
                  <span className={`score-diag-pill ${activeClip.score_detail.proof <= 6 ? 'is-weak' : ''}`}>
                    卖点 {activeClip.score_detail.proof}
                  </span>
                  <span className={`score-diag-pill ${activeClip.score_detail.human_feel <= 6 ? 'is-weak' : ''}`}>
                    真人 {activeClip.score_detail.human_feel}
                  </span>
                  <span className={`score-diag-pill ${activeClip.score_detail.cta_clarity <= 6 ? 'is-weak' : ''}`}>
                    转化 {activeClip.score_detail.cta_clarity}
                  </span>
                </div>
                <div className="score-diag-note">
                  {activeClip.score_detail.stage_hint} · {activeClip.score_detail.bottleneck}
                </div>
              </div>
            ) : null}
          </div>

          <div className={`compliance-banner ${detectedRisks.length > 0 ? 'is-risk' : 'is-safe'}`}>
            {detectedRisks.length > 0 ? (
              <>
                <AlertTriangle size={15} style={{ flexShrink: 0 }} />
                <span style={{ flex: 1 }}>检测到敏感极限词：{detectedRisks.join('、')}</span>
                <button
                  className="btn btn-gold"
                  style={{ padding: '4px 10px', fontSize: 12 }}
                  onClick={handleInlineFixRisk}
                >
                  一键换成合规词
                </button>
              </>
            ) : (
              <>
                <CheckCircle2 size={15} />
                <span>千川广告合规预检通过（0 敏感词）</span>
              </>
            )}
          </div>

          <div>
            <label className="field-label">前 3.5 秒吸睛大字（Hook）</label>
            <input
              key={`hk_${flashKey}`}
              data-updated={flashKey > 0 ? 'true' : 'false'}
              className="field-input"
              value={hookText}
              onChange={(e) => setHookText(e.target.value)}
              placeholder="例如：线下买贵了？源头直发实测对比"
            />
          </div>

          <div>
            <label className="field-label">左上角参数角标</label>
            <input
              className="field-input"
              value={badgeText}
              onChange={(e) => setBadgeText(e.target.value)}
              placeholder="例如：316L母婴级内胆 · 12小时锁温"
            />
          </div>

          <div>
            <label className="field-label">结尾信任行动条</label>
            <input
              className="field-input"
              value={ctaText}
              onChange={(e) => setCtaText(e.target.value)}
              placeholder="例如：现货直发 · 7天无理由 · 运费险"
            />
          </div>

          <label className="mirror-toggle-box">
            <input
              type="checkbox"
              checked={mirrorHorizontal}
              onChange={(e) => setMirrorHorizontal(e.target.checked)}
            />
            <span>画面水平镜像翻转（去重过审，字幕保持正向）</span>
          </label>

          <div>
            <label className="field-label">逐句卡拉 OK 字幕（共 {captions.length} 条）</label>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {captions.map((cap, idx) => {
                const s = getStartSec(cap);
                const e = getEndSec(cap);
                return (
                  <div key={idx} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <span
                      style={{
                        fontSize: 11,
                        color: '#9ca3af',
                        minWidth: 74,
                        fontVariantNumeric: 'tabular-nums',
                      }}
                    >
                      {s.toFixed(1)}-{e.toFixed(1)}s
                    </span>
                    <input
                      className="field-input"
                      value={cap.text || ''}
                      onChange={(ev) => {
                        const next = [...captions];
                        next[idx] = { ...cap, text: ev.target.value };
                        setCaptions(next);
                      }}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        <div className="drawer-footer">
          {activeClip.has_prev_version && onUndoRerender ? (
            <button
              className="btn"
              style={{ marginRight: 'auto' }}
              onClick={async () => {
                await onUndoRerender(activeClip.id);
                onClose();
              }}
            >
              <RotateCcw size={13} />
              <span>恢复上一版成片</span>
            </button>
          ) : null}
          <button className="btn" onClick={onClose}>
            取消
          </button>
          <button className="btn btn-gold" onClick={handleSave} disabled={submitting}>
            {submitting ? '正在提交...' : '重新生成成片'}
          </button>
        </div>
      </div>
    </div>
  );
}
