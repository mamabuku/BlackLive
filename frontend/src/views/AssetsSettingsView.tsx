import { useEffect, useState } from 'react';
import { CheckCircle2, Info, Plus, RefreshCw, Trash2, AlertTriangle } from 'lucide-react';
import { SlidingPills } from '../motion/Primitives';
import {
  createLexicon,
  deleteLexicon,
  type HealthInfo,
  type LexiconItem,
} from '../api/client';
import type { ToastItem } from '../components/ToastHost';

interface AssetsSettingsViewProps {
  lexicon: LexiconItem[];
  health: HealthInfo | null;
  initialSubTab?: 'lexicon' | 'runtime';
  onRefreshLexicon: () => Promise<void>;
  onRefreshHealth: () => Promise<void>;
  pushToast: (toast: Omit<ToastItem, 'id'>, ttlMs?: number) => void;
}

const ASR_LABELS: Record<string, string> = {
  mlx_whisper: 'mlx-whisper（Apple Silicon 本地）',
  faster_whisper: 'faster-whisper（本地 CPU/CUDA）',
  openai: 'OpenAI 兼容云端 ASR',
};

export function AssetsSettingsView({
  lexicon,
  health,
  initialSubTab = 'lexicon',
  onRefreshLexicon,
  onRefreshHealth,
  pushToast,
}: AssetsSettingsViewProps) {
  const [subTab, setSubTab] = useState<'lexicon' | 'runtime'>(initialSubTab);
  const [kind, setKind] = useState<'typo' | 'risk_word'>('typo');
  const [srcTerm, setSrcTerm] = useState('');
  const [tgtTerm, setTgtTerm] = useState('');
  const [confirmLexId, setConfirmLexId] = useState<string | null>(null);
  const [refreshingHealth, setRefreshingHealth] = useState(false);

  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab]);

  const handleAddLex = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!srcTerm.trim()) return;
    try {
      await createLexicon({ kind, source_term: srcTerm.trim(), target_term: tgtTerm.trim() });
      setSrcTerm('');
      setTgtTerm('');
      await onRefreshLexicon();
      pushToast({ kind: 'success', message: '已添加到词库并实时生效' });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '添加词条失败',
      });
    }
  };

  const handleDeleteLex = async (item: LexiconItem) => {
    if (confirmLexId !== item.id) {
      setConfirmLexId(item.id);
      window.setTimeout(() => setConfirmLexId((cur) => (cur === item.id ? null : cur)), 3000);
      return;
    }
    setConfirmLexId(null);
    try {
      await deleteLexicon(item.id);
      await onRefreshLexicon();
      pushToast({
        kind: 'info',
        message: `已移除词条「${item.source_term}」`,
        actionLabel: '撤回',
        onAction: async () => {
          try {
            await createLexicon({
              kind: item.kind,
              source_term: item.source_term,
              target_term: item.target_term || '',
            });
            await onRefreshLexicon();
          } catch (err) {
            pushToast({
              kind: 'error',
              message: err instanceof Error ? err.message : '撤回失败',
            });
          }
        },
      });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '删除词条失败',
      });
    }
  };

  const handleRefreshHealth = async () => {
    setRefreshingHealth(true);
    try {
      await onRefreshHealth();
      pushToast({ kind: 'success', message: '已刷新运行环境状态' }, 2500);
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '获取运行环境状态失败',
      });
    } finally {
      setRefreshingHealth(false);
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">词库与设置</h1>
          <p className="page-subtitle">
            管理直播行业同音纠错词、千川敏感违禁词及合规替换词，并查看本机运行环境与连接状态。
          </p>
        </div>
      </div>

      <SlidingPills
        variant="dim"
        value={subTab}
        onChange={setSubTab}
        options={[
          { value: 'lexicon', label: `热词与违禁词库 (${lexicon.length})` },
          { value: 'runtime', label: '运行环境与模式' },
        ]}
      />

      {subTab === 'lexicon' ? (
        <div className="panel-card">
          <div className="panel-title">动态词库管理（实时生效于转写纠错、抽屉预检与一键合规替换）</div>
          <form onSubmit={handleAddLex} className="inline-add-form" style={{ marginBottom: 16 }}>
            <select
              className="field-input"
              style={{ maxWidth: 180 }}
              value={kind}
              onChange={(e) => setKind(e.target.value as 'typo' | 'risk_word')}
            >
              <option value="typo">同音错字纠错</option>
              <option value="risk_word">千川违禁词</option>
            </select>
            <input
              className="field-input"
              placeholder={kind === 'typo' ? '误识别词（如：小黄测）' : '违禁词（如：全网最低）'}
              value={srcTerm}
              onChange={(e) => setSrcTerm(e.target.value)}
            />
            <input
              className="field-input"
              placeholder={
                kind === 'typo'
                  ? '正确词（如：小黄车）'
                  : '合规替换词（选填，如：源头直降；留空则直接剔除）'
              }
              value={tgtTerm}
              onChange={(e) => setTgtTerm(e.target.value)}
            />
            <button type="submit" className="btn btn-gold">
              <Plus size={14} />
              <span>添加词条</span>
            </button>
          </form>

          <div className="room-list">
            {lexicon.map((item) => {
              const isConfirm = confirmLexId === item.id;
              return (
                <div key={item.id} className="ledger-row">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <span className={`badge ${item.kind === 'risk_word' ? 'badge-risk' : 'badge-vision'}`}>
                      {item.kind === 'risk_word' ? '违禁词' : '纠错词'}
                    </span>
                    <strong>{item.source_term}</strong>
                    {item.target_term ? (
                      <span className="clip-meta">→ {item.target_term}</span>
                    ) : item.kind === 'risk_word' ? (
                      <span className="clip-meta">→ 直接剔除</span>
                    ) : null}
                  </div>
                  <button
                    className={`btn ${isConfirm ? 'btn-danger-soft' : ''}`}
                    onClick={() => void handleDeleteLex(item)}
                  >
                    <Trash2 size={13} />
                    {isConfirm ? <span style={{ fontSize: 11 }}>确认?</span> : null}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {subTab === 'runtime' ? (
        <div className="panel-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
            <div className="panel-title" style={{ marginBottom: 0 }}>
              本机运行环境与连接状态（实时来自 /api/health）
            </div>
            <button
              className="btn"
              onClick={() => void handleRefreshHealth()}
              disabled={refreshingHealth}
            >
              <RefreshCw size={13} className={refreshingHealth ? 'spin-icon' : ''} />
              <span>刷新状态</span>
            </button>
          </div>

          <div className="strategy-callout" style={{ marginBottom: 16 }}>
            <Info size={15} style={{ flexShrink: 0, marginTop: 2 }} />
            <div>
              支持 <strong>WorkBuddy 0 Key 直驱</strong>：无需额外购买 API Key，在 WorkBuddy 中直接完成高光选段与文案改写并推送到本工作台渲染出片；也支持在项目根目录 <code>.env</code> 中选填 DeepSeek / OpenAI / 硅基流动 Key，开启全自动无人值守跟播与内置 AI 改写。
            </div>
          </div>

          <div className="runtime-status-grid">
            <div className="runtime-status-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 13 }}>LLM 文案与选段</strong>
                <span className={`badge ${health?.llm_configured ? 'badge-safe' : 'badge-vision'}`}>
                  {health?.llm_configured ? 'AI 顾问已连接' : '本地免 Key 模式'}
                </span>
              </div>
              <div className="clip-meta">
                {health?.llm_configured
                  ? `当前提供方：${health.llm_provider || 'OpenAI 兼容接口'}`
                  : '未配置外部 Key，当前使用本地规则引擎（可通过 WorkBuddy 免费驱动）'}
              </div>
            </div>

            <div className="runtime-status-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 13 }}>语音转写（ASR）</strong>
                <span className={`badge ${health?.asr_ready ? 'badge-safe' : 'badge-risk'}`}>
                  {health?.asr_ready ? '已就绪' : '未就绪'}
                </span>
              </div>
              <div className="clip-meta">
                引擎：{health ? ASR_LABELS[health.asr_provider] || health.asr_provider : '检测中...'}
              </div>
              {health?.asr_hint ? (
                <div className="clip-meta" style={{ color: health.asr_ready ? 'var(--text-secondary)' : 'var(--danger-ink)' }}>
                  {health.asr_hint}
                </div>
              ) : null}
            </div>

            <div className="runtime-status-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 13 }}>FFmpeg 音视频引擎</strong>
                <span className={`badge ${health?.ffmpeg_ok ? 'badge-safe' : 'badge-risk'}`}>
                  {health?.ffmpeg_ok ? '已就绪' : '未检测到'}
                </span>
              </div>
              <div className="clip-meta" style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                {health?.ffmpeg_ok ? (
                  <>
                    <CheckCircle2 size={13} style={{ color: 'var(--success-ink)' }} />
                    <span>可正常裁边、编码与提取干净底片</span>
                  </>
                ) : (
                  <>
                    <AlertTriangle size={13} style={{ color: 'var(--danger-ink)' }} />
                    <span>请先安装 ffmpeg 并加入系统 PATH</span>
                  </>
                )}
              </div>
            </div>

            <div className="runtime-status-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 13 }}>Remotion 花字渲染</strong>
                <span className={`badge ${health?.remotion_ready ? 'badge-safe' : 'badge-risk'}`}>
                  {health?.remotion_ready ? '已就绪' : '未就绪'}
                </span>
              </div>
              <div className="clip-meta">
                {health?.remotion_ready
                  ? '9:16 电影级花字与逐词字幕引擎就绪'
                  : '请先运行 setup.py --install 安装 remotion 依赖'}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
