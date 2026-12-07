import { useCallback, useEffect, useRef, useState } from 'react';
import { Upload } from 'lucide-react';
import {
  batchAddBasket,
  batchDeleteClips,
  batchUpdateClipStatus,
  deleteClip,
  emptyTrash,
  exportJianyingDraft,
  fetchGlobalBasketClips,
  fetchHealth,
  fetchLexicon,
  fetchProducts,
  fetchPublishBatches,
  fetchRooms,
  fetchSessionClips,
  fetchSessions,
  fissionClip,
  fixClipRisk,
  patchClip,
  purgeClip,
  rerenderClip,
  restoreClips,
  undoRerenderClip,
  uploadSession,
  type CaptionItem,
  type ClipItem,
  type HealthInfo,
  type LexiconItem,
  type LiveRoomItem,
  type NavTab,
  type ProductItem,
  type PublishBatchItem,
  type SessionItem,
} from './api/client';
import { RerenderDrawer } from './components/RerenderDrawer';
import { Sidebar } from './components/Sidebar';
import { ToastHost, type ToastItem } from './components/ToastHost';
import { usePresence, useTheme } from './motion/hooks';
import { AssetsSettingsView } from './views/AssetsSettingsView';
import { ClipsGalleryView } from './views/ClipsGalleryView';
import { MonitorView } from './views/MonitorView';
import { PublishCenterView } from './views/PublishCenterView';
import { SessionsProductsView } from './views/SessionsProductsView';

export default function App() {
  const { mode: themeMode, cycleTheme } = useTheme();
  const [activeTab, setActiveTab] = useState<NavTab>('clips');
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [activeSessionId, setActiveSessionId] = useState('__all__');
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [trashedCount, setTrashedCount] = useState(0);
  const [basketClips, setBasketClips] = useState<ClipItem[]>([]);
  const [basketBumpKey, setBasketBumpKey] = useState(0);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [rooms, setRooms] = useState<LiveRoomItem[]>([]);
  const [batches, setBatches] = useState<PublishBatchItem[]>([]);
  const [lexicon, setLexicon] = useState<LexiconItem[]>([]);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [assetsSubTab, setAssetsSubTab] = useState<'lexicon' | 'runtime'>('lexicon');

  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [globalDragging, setGlobalDragging] = useState(false);
  const dragDepthRef = useRef(0);
  const dropPresence = usePresence(globalDragging ? true : null, 180);

  const [editingClip, setEditingClip] = useState<ClipItem | null>(null);
  const [fissioningId, setFissioningId] = useState<string | null>(null);
  const [jianyingClipId, setJianyingClipId] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const globalFileInputRef = useRef<HTMLInputElement>(null);

  const pushToast = useCallback((toast: Omit<ToastItem, 'id'>, ttlMs = 5500) => {
    const id = `t_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [...prev.slice(-3), { ...toast, ttlMs, id }]);
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((x) => x.id !== id));
  }, []);

  const refreshSessions = useCallback(async () => {
    const list = await fetchSessions();
    setSessions(list);
    return list;
  }, []);

  const refreshClips = useCallback(async () => {
    if (!activeSessionId) return;
    const [{ clips: list, trashedCount: tCount }, globalBasket] = await Promise.all([
      fetchSessionClips(activeSessionId),
      fetchGlobalBasketClips(),
    ]);
    setClips(list);
    setTrashedCount(tCount);
    setBasketClips(globalBasket);
  }, [activeSessionId]);

  const refreshProducts = useCallback(async () => {
    setProducts(await fetchProducts());
  }, []);

  const refreshRooms = useCallback(async () => {
    setRooms(await fetchRooms());
  }, []);

  const refreshBatches = useCallback(async () => {
    setBatches(await fetchPublishBatches());
  }, []);

  const refreshLexicon = useCallback(async () => {
    setLexicon(await fetchLexicon());
  }, []);

  const refreshHealth = useCallback(async () => {
    setHealth(await fetchHealth());
  }, []);

  useEffect(() => {
    void Promise.all([
      refreshHealth(),
      refreshSessions(),
      fetchGlobalBasketClips().then(setBasketClips),
      refreshProducts(),
      refreshRooms().then(async () => {
        const rs = await fetchRooms();
        if (rs.some((r) => r.status === 'recording')) {
          setActiveSessionId('__live__');
        }
      }),
      refreshBatches(),
      refreshLexicon(),
    ]).catch((err) => {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '初始化数据失败' });
    });
  }, [refreshHealth, refreshSessions, refreshProducts, refreshRooms, refreshBatches, refreshLexicon, pushToast]);

  useEffect(() => {
    if (activeSessionId) {
      void refreshClips().catch((err) =>
        pushToast({ kind: 'error', message: err instanceof Error ? err.message : '加载成片失败' })
      );
    }
  }, [activeSessionId, refreshClips, pushToast]);

  const busyClipsCount = clips.filter((c) => c.status === 'rendering' || c.status === 'pending').length;

  useEffect(() => {
    const activeSess = sessions.find((s) => s.id === activeSessionId);
    const hasBusySess =
      activeSess && ['processing', 'transcribing', 'selecting', 'rendering'].includes(activeSess.status);
    const hasBusyRoom = rooms.some((r) => r.status !== 'idle');
    if (busyClipsCount === 0 && !hasBusySess && !hasBusyRoom) return;

    const timer = window.setInterval(() => {
      void refreshClips();
      void refreshSessions();
      void refreshRooms();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [busyClipsCount, sessions, rooms, activeSessionId, refreshClips, refreshSessions, refreshRooms]);

  const handleUploadFile = async (file: File) => {
    setUploadProgress(0);
    try {
      const created = await uploadSession(file, setUploadProgress);
      await refreshSessions();
      setActiveSessionId(created.id);
      setActiveTab('clips');
      pushToast({ kind: 'info', message: `已上传「${created.title}」，系统正在后台自动切片...` });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '上传失败' });
    } finally {
      setUploadProgress(null);
    }
  };

  const handleRerender = async (
    clipId: string,
    payload: {
      hook_text: string;
      badge_text: string;
      cta_text: string;
      captions: CaptionItem[];
      mirror_horizontal?: boolean;
    }
  ) => {
    await rerenderClip(clipId, payload);
    await refreshClips();
    pushToast({ kind: 'success', message: '已提交后台重新生成成片，你可以继续看其他切片' });
  };

  const handleUndoRerender = async (clipId: string) => {
    try {
      await undoRerenderClip(clipId);
      await refreshClips();
      pushToast({ kind: 'info', message: '正在恢复上一版成片...' });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '恢复上一版失败' });
    }
  };

  const handleFission = async (clip: ClipItem) => {
    setFissioningId(clip.id);
    try {
      await fissionClip(clip.id);
      await refreshClips();
      pushToast({ kind: 'success', message: `已为「${clip.title}」生成 3 条新开头变体` });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '裂变失败' });
    } finally {
      setFissioningId(null);
    }
  };

  const handleExportJianying = async (clip: ClipItem) => {
    setJianyingClipId(clip.id);
    try {
      const res = await exportJianyingDraft(clip.id);
      if (res.mode === 'local_imported') {
        pushToast(
          {
            kind: 'success',
            message: `已一键导入剪映草稿箱（${res.draft_name || clip.id}），直接打开剪映 Pro 即可编辑`,
          },
          6500
        );
      } else {
        const a = document.createElement('a');
        a.href = res.zip_url;
        a.download = `${res.draft_name || `jianying_${clip.id}`}.zip`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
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
      setJianyingClipId(null);
    }
  };

  const handleToggleBasket = async (clip: ClipItem) => {
    const nextStatus = clip.review_status === 'basket' ? 'pending' : 'basket';
    setClips((prev) => prev.map((c) => (c.id === clip.id ? { ...c, review_status: nextStatus } : c)));
    if (nextStatus === 'basket') setBasketBumpKey((k) => k + 1);
    try {
      await patchClip(clip.id, { review_status: nextStatus });
      await refreshClips();
      pushToast({
        kind: 'success',
        message: nextStatus === 'basket' ? '已加入投流篮' : '已移出投流篮',
        actionLabel: '撤回',
        onAction: async () => {
          await patchClip(clip.id, { review_status: clip.review_status });
          await refreshClips();
        },
      });
    } catch (err) {
      setClips((prev) => prev.map((c) => (c.id === clip.id ? { ...c, review_status: clip.review_status } : c)));
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '操作失败' });
    }
  };

  const handleFixRisk = async (clip: ClipItem) => {
    try {
      await fixClipRisk(clip.id);
      await refreshClips();
      pushToast({ kind: 'success', message: `已自动替换「${clip.title}」中的敏感词并重出成片` });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '敏感词替换失败' });
    }
  };

  const handleBatchBasket = async () => {
    if (!activeSessionId) return;
    try {
      const res = await batchAddBasket(activeSessionId);
      await refreshClips();
      if (res.updated === 0) {
        pushToast({ kind: 'info', message: '当前没有新增符合高分合规标准的好片了' });
        return;
      }
      setBasketBumpKey((k) => k + 1);
      pushToast({
        kind: 'success',
        message: `已自动挑选 ${res.updated} 条高分合规成片加入投流篮`,
        actionLabel: '撤回',
        onAction: async () => {
          await restoreClips(res.previous_statuses);
          await refreshClips();
        },
      });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '批量入篮失败' });
    }
  };

  const handleDeleteClip = async (clipId: string) => {
    try {
      const res = await deleteClip(clipId);
      await refreshClips();
      pushToast({
        kind: 'info',
        message: '已移入回收站',
        actionLabel: '撤回',
        onAction: async () => {
          await restoreClips(res.previous_statuses);
          await refreshClips();
        },
      });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '删除失败' });
    }
  };

  const handleBatchDelete = async (clipIds: string[]) => {
    try {
      const res = await batchDeleteClips(clipIds);
      await refreshClips();
      pushToast({
        kind: 'info',
        message: `已将 ${res.deleted} 条成片移入回收站`,
        actionLabel: '撤回',
        onAction: async () => {
          await restoreClips(res.previous_statuses);
          await refreshClips();
        },
      });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '批量删除失败' });
    }
  };

  const handleBatchStatus = async (clipIds: string[], status: 'basket' | 'pending') => {
    try {
      await batchUpdateClipStatus(clipIds, status);
      await refreshClips();
      if (status === 'basket') setBasketBumpKey((k) => k + 1);
      pushToast({
        kind: 'success',
        message: status === 'basket' ? `已将 ${clipIds.length} 条成片加入投流篮` : `已将 ${clipIds.length} 条成片移出投流篮`,
      });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '批量更新状态失败' });
    }
  };

  const handleRestoreOne = async (clipId: string) => {
    try {
      await restoreClips({ [clipId]: 'pending' });
      await refreshClips();
      pushToast({ kind: 'success', message: '已恢复到成片库' });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '恢复失败' });
    }
  };

  const handlePurgeOne = async (clipId: string) => {
    try {
      await purgeClip(clipId);
      await refreshClips();
      pushToast({ kind: 'info', message: '已彻底删除该成片文件' });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '彻底删除失败' });
    }
  };

  const handleEmptyTrash = async () => {
    try {
      const res = await emptyTrash();
      await refreshClips();
      setActiveSessionId('__all__');
      pushToast({ kind: 'info', message: `已清空回收站（清理 ${res.purged} 条）` });
    } catch (err) {
      pushToast({ kind: 'error', message: err instanceof Error ? err.message : '清空回收站失败' });
    }
  };

  return (
    <div
      className="workbench-layout"
      onDragEnter={(e) => {
        if (e.dataTransfer.types.includes('Files')) {
          e.preventDefault();
          dragDepthRef.current += 1;
          setGlobalDragging(true);
        }
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes('Files')) e.preventDefault();
      }}
      onDragLeave={() => {
        dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
        if (dragDepthRef.current === 0) setGlobalDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        dragDepthRef.current = 0;
        setGlobalDragging(false);
        const f = e.dataTransfer.files?.[0];
        if (f && (f.type.startsWith('video/') || /\.(mp4|mov|mkv|flv)$/i.test(f.name))) {
          void handleUploadFile(f);
        }
      }}
    >
      <input
        ref={globalFileInputRef}
        type="file"
        accept=".mp4,.mov,.mkv,.flv,video/*"
        style={{ display: 'none' }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleUploadFile(f);
          e.target.value = '';
        }}
      />

      {dropPresence.rendered ? (
        <div className="global-drop-overlay" data-state={dropPresence.state}>
          <div className="global-drop-box">
            <Upload size={36} style={{ marginBottom: 10 }} />
            <div style={{ fontSize: 18, fontWeight: 700 }}>松手即可导入录屏并自动切片</div>
            <div style={{ fontSize: 13, color: '#e5e7eb', marginTop: 6 }}>
              自动去黑边 · 语音识别 · 自动挑高光 · 违禁词预检
            </div>
          </div>
        </div>
      ) : null}

      <Sidebar
        activeTab={activeTab}
        onSelectTab={(tab) => {
          if (tab === 'assets') setAssetsSubTab('lexicon');
          setActiveTab(tab);
        }}
        onOpenRuntimeStatus={() => {
          setAssetsSubTab('runtime');
          setActiveTab('assets');
        }}
        basketCount={basketClips.length}
        basketBumpKey={basketBumpKey}
        clipsCount={clips.length}
        busyCount={busyClipsCount}
        health={health}
        themeMode={themeMode}
        onCycleTheme={cycleTheme}
      />

      <main className="workbench-main">
        <div key={activeTab} className="view-stage">
          {activeTab === 'clips' ? (
            <ClipsGalleryView
              sessions={sessions}
              activeSessionId={activeSessionId}
              onSelectSession={setActiveSessionId}
              clips={clips}
              trashedCount={trashedCount}
              basketCount={basketClips.length}
              products={products}
              onEdit={setEditingClip}
              onFission={handleFission}
              onToggleBasket={handleToggleBasket}
              onExportJianying={handleExportJianying}
              onFixRisk={handleFixRisk}
              onBatchBasket={handleBatchBasket}
              onDeleteClip={handleDeleteClip}
              onBatchDelete={handleBatchDelete}
              onBatchStatus={handleBatchStatus}
              onRestoreOne={handleRestoreOne}
              onPurgeOne={handlePurgeOne}
              onEmptyTrash={handleEmptyTrash}
              onOpenPublish={() => setActiveTab('publish')}
              onPickUpload={() => globalFileInputRef.current?.click()}
              fissioningId={fissioningId}
              jianyingClipId={jianyingClipId}
            />
          ) : null}

          {activeTab === 'monitor' ? (
            <MonitorView
              rooms={rooms}
              products={products}
              onRefreshRooms={refreshRooms}
              onUploadFile={handleUploadFile}
              uploadProgress={uploadProgress}
              pushToast={pushToast}
            />
          ) : null}

          {activeTab === 'sessions' ? (
            <SessionsProductsView
              sessions={sessions}
              activeSessionId={
                activeSessionId === '__all__' || activeSessionId === '__live__' || activeSessionId === '__trash__'
                  ? sessions[0]?.id || ''
                  : activeSessionId
              }
              onSelectSession={setActiveSessionId}
              products={products}
              onRefreshProducts={refreshProducts}
              onGoMonitor={() => setActiveTab('monitor')}
              onCutCreated={async (title) => {
                await refreshClips();
                pushToast({
                  kind: 'success',
                  message: `「${title}」已提交后台生成成片`,
                  actionLabel: '去看成片',
                  onAction: () => setActiveTab('clips'),
                });
              }}
              pushToast={pushToast}
            />
          ) : null}

          {activeTab === 'publish' ? (
            <PublishCenterView
              basketClips={basketClips}
              products={products}
              batches={batches}
              health={health}
              onRefreshClips={refreshClips}
              onRefreshBatches={refreshBatches}
              onBatchBasket={handleBatchBasket}
              onGoClips={() => setActiveTab('clips')}
              pushToast={pushToast}
            />
          ) : null}

          {activeTab === 'assets' ? (
            <AssetsSettingsView
              lexicon={lexicon}
              health={health}
              initialSubTab={assetsSubTab}
              onRefreshLexicon={refreshLexicon}
              onRefreshHealth={refreshHealth}
              pushToast={pushToast}
            />
          ) : null}
        </div>
      </main>

      <RerenderDrawer
        clip={editingClip}
        health={health}
        lexicon={lexicon}
        onClose={() => setEditingClip(null)}
        onSubmit={handleRerender}
        onUndoRerender={handleUndoRerender}
        pushToast={pushToast}
      />

      <ToastHost toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
