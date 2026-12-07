import { useRef, useState } from 'react';
import { ChevronDown, Play, Plus, Radio, Scissors, Search, Square, Trash2, Upload } from 'lucide-react';
import { Collapse } from '../motion/Primitives';
import {
  createRoom,
  deleteRoom,
  flushRoomSegment,
  probeRoom,
  startRoomMonitor,
  stopRoomMonitor,
  type LiveRoomItem,
  type ProductItem,
} from '../api/client';
import type { ToastItem } from '../components/ToastHost';

interface MonitorViewProps {
  rooms: LiveRoomItem[];
  products: ProductItem[];
  onRefreshRooms: () => Promise<void>;
  onUploadFile: (file: File) => void;
  uploadProgress: number | null;
  pushToast: (toast: Omit<ToastItem, 'id'>, ttlMs?: number) => void;
}

export function MonitorView({
  rooms,
  products,
  onRefreshRooms,
  onUploadFile,
  uploadProgress,
  pushToast,
}: MonitorViewProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [roomUrl, setRoomUrl] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [name, setName] = useState('');
  const [spuId, setSpuId] = useState('');
  const [segmentSec, setSegmentSec] = useState(600);
  const [clipDurMode, setClipDurMode] = useState('cart_30_50');
  const [adding, setAdding] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmDelId, setConfirmDelId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [shakeUrl, setShakeUrl] = useState(false);

  const handleAddRoom = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!roomUrl.trim()) {
      setShakeUrl(true);
      window.setTimeout(() => setShakeUrl(false), 360);
      pushToast({ kind: 'error', message: '请先粘贴抖音直播间链接、房间号或分享口令' });
      return;
    }
    setAdding(true);
    try {
      const created = await createRoom({
        name: name.trim(),
        room_url: roomUrl.trim(),
        spu_id: spuId,
        segment_sec: segmentSec,
        clip_dur_mode: clipDurMode,
        auto_start: true,
      });
      setRoomUrl('');
      setName('');
      await onRefreshRooms();
      pushToast({ kind: 'success', message: `已添加「${created.name}」并开启自动跟播` });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '添加直播间失败',
      });
    } finally {
      setAdding(false);
    }
  };

  const handleProbe = async (id: string) => {
    setBusyId(id);
    try {
      const res = await probeRoom(id);
      await onRefreshRooms();
      pushToast({ kind: res.is_live ? 'success' : 'info', message: res.message });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '检测开播状态失败',
      });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleMonitor = async (room: LiveRoomItem) => {
    setBusyId(room.id);
    try {
      if (room.status === 'idle') {
        await startRoomMonitor(room.id);
        pushToast({ kind: 'success', message: `已开启「${room.name}」自动跟播` });
      } else {
        await stopRoomMonitor(room.id);
        pushToast({ kind: 'info', message: `已停止「${room.name}」跟播` });
      }
      await onRefreshRooms();
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '切换跟播状态失败',
      });
    } finally {
      setBusyId(null);
    }
  };

  const handleFlushRoom = async (room: LiveRoomItem) => {
    setBusyId(room.id);
    try {
      await flushRoomSegment(room.id);
      await onRefreshRooms();
      pushToast({ kind: 'success', message: `已截出「${room.name}」当前录制分段并开始处理` });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '截出当前片段失败',
      });
    } finally {
      setBusyId(null);
    }
  };

  const handleDeleteRoom = async (room: LiveRoomItem) => {
    if (confirmDelId !== room.id) {
      setConfirmDelId(room.id);
      window.setTimeout(() => setConfirmDelId((cur) => (cur === room.id ? null : cur)), 3000);
      return;
    }
    setConfirmDelId(null);
    try {
      await deleteRoom(room.id);
      await onRefreshRooms();
      pushToast({
        kind: 'info',
        message: `已移除直播间「${room.name}」`,
        actionLabel: '撤回',
        onAction: async () => {
          try {
            await createRoom({
              name: room.name,
              room_url: room.room_url,
              spu_id: room.spu_id || '',
              segment_sec: room.segment_sec,
              clip_dur_mode: room.clip_dur_mode || 'cart_30_50',
              auto_start: false,
            });
            await onRefreshRooms();
          } catch (err) {
            pushToast({
              kind: 'error',
              message: err instanceof Error ? err.message : '撤回移除直播间失败',
            });
          }
        },
      });
    } catch (err) {
      pushToast({
        kind: 'error',
        message: err instanceof Error ? err.message : '移除直播间失败',
      });
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">导入与跟播</h1>
          <p className="page-subtitle">
            贴入抖音直播间链接即可自动跟播抓流、分段切片；也可直接拖入本地录屏文件。
          </p>
        </div>
      </div>

      <div className="two-col-grid">
        <div className="panel-card">
          <div className="panel-title">
            <Radio size={16} style={{ color: 'var(--gold-ink)' }} />
            <span>添加抖音直播间自动跟播</span>
          </div>
          <form onSubmit={handleAddRoom} className="form-stack">
            <div>
              <label className="field-label">直播间链接、房间号或抖音分享口令</label>
              <input
                className={`field-input ${shakeUrl ? 'is-shaking' : ''}`}
                value={roomUrl}
                onChange={(e) => setRoomUrl(e.target.value)}
                placeholder="直接粘贴 https://live.douyin.com/... 或房间号"
              />
            </div>

            <div>
              <button
                type="button"
                className="btn"
                style={{ fontSize: 12, padding: '4px 10px' }}
                onClick={() => setShowAdvanced((v) => !v)}
              >
                <ChevronDown
                  size={13}
                  style={{
                    transform: showAdvanced ? 'rotate(180deg)' : 'none',
                    transition: 'transform var(--dur-micro) var(--ease-out-quick)',
                  }}
                />
                <span>更多偏好设置（系统已按挂车直投自动预设）</span>
              </button>
            </div>

            <Collapse open={showAdvanced}>
              <div className="form-row-2" style={{ paddingTop: 4 }}>
                <div>
                  <label className="field-label">自定义备注名（不填自动获取主播名）</label>
                  <input
                    className="field-input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="自动获取"
                  />
                </div>
                <div>
                  <label className="field-label">默认绑定商品</label>
                  <select
                    className="field-input"
                    value={spuId}
                    onChange={(e) => setSpuId(e.target.value)}
                  >
                    <option value="">自动识别匹配</option>
                    {products.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.spu_code} · {p.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label">自动切片分段时长</label>
                  <select
                    className="field-input"
                    value={segmentSec}
                    onChange={(e) => setSegmentSec(Number(e.target.value))}
                  >
                    <option value={600}>每 10 分钟一段（推荐）</option>
                    <option value={900}>每 15 分钟一段</option>
                    <option value={300}>每 5 分钟一段</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">目标成片时长带</label>
                  <select
                    className="field-input"
                    value={clipDurMode}
                    onChange={(e) => setClipDurMode(e.target.value)}
                  >
                    <option value="cart_30_50">挂车直投 30~50s（默认）</option>
                    <option value="feed_18_30">直播间引流 18~30s</option>
                  </select>
                </div>
              </div>
            </Collapse>

            <button type="submit" className="btn btn-gold" disabled={adding} style={{ alignSelf: 'flex-start' }}>
              <Plus size={15} />
              <span>{adding ? '正在解析并开启...' : '添加并开启跟播'}</span>
            </button>
          </form>
        </div>

        <div
          className={`panel-card upload-big-dropzone ${dragging ? 'dragging' : ''}`}
          onClick={() => inputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (e.dataTransfer.files?.[0]) onUploadFile(e.dataTransfer.files[0]);
          }}
        >
          <Upload size={28} style={{ color: 'var(--gold-ink)' }} />
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            {uploadProgress !== null
              ? `正在上传直播录屏... ${uploadProgress}%`
              : '拖入本地直播录屏，或点击选择视频'}
          </div>
          <div className="clip-meta">
            支持 MP4 / MOV / FLV，自动去黑边、语音识别、挑高光并生成千川成片
          </div>
          <input
            ref={inputRef}
            type="file"
            accept=".mp4,.mov,.mkv,.flv,video/*"
            style={{ display: 'none' }}
            onChange={(e) => {
              if (e.target.files?.[0]) onUploadFile(e.target.files[0]);
            }}
          />
        </div>
      </div>

      {rooms.length > 0 ? (
        <div className="panel-card">
          <div className="panel-title">已添加直播间（{rooms.length}）</div>
          <div className="room-list">
            {rooms.map((r) => {
              const isRunning = r.status !== 'idle';
              const prod = products.find((p) => p.id === r.spu_id);
              const isConfirm = confirmDelId === r.id;
              return (
                <div key={r.id} className="room-row">
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span className={`badge ${isRunning ? 'badge-safe' : 'badge-vision'}`}>
                        {r.status === 'recording' ? '录制切片中' : isRunning ? '监听待命中' : '未启动'}
                      </span>
                      <strong style={{ fontSize: 14 }}>{r.name}</strong>
                      {prod ? <span className="spu-tag">{prod.spu_code}</span> : null}
                    </div>
                    <div className="clip-meta" style={{ marginTop: 4 }}>
                      {r.room_url} · 每 {Math.round(r.segment_sec / 60)} 分钟自动分段
                    </div>
                    <div className="clip-meta" style={{ color: 'var(--gold-callout-text)', marginTop: 2 }}>
                      {r.last_check_msg || '就绪'}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      className="btn"
                      onClick={() => handleProbe(r.id)}
                      disabled={busyId === r.id}
                    >
                      <Search size={14} />
                      <span>立即检测</span>
                    </button>
                    {r.status === 'recording' ? (
                      <button
                        className="btn btn-gold"
                        onClick={() => void handleFlushRoom(r)}
                        disabled={busyId === r.id}
                      >
                        <Scissors size={14} />
                        <span>立即截出当前片段</span>
                      </button>
                    ) : null}
                    <button
                      className={`btn ${isRunning ? 'btn-danger-soft' : 'btn-gold'}`}
                      onClick={() => handleToggleMonitor(r)}
                      disabled={busyId === r.id}
                    >
                      {isRunning ? <Square size={14} /> : <Play size={14} />}
                      <span>{isRunning ? '停止跟播' : '开启自动跟播'}</span>
                    </button>
                    <button
                      className={`btn ${isConfirm ? 'btn-danger-soft' : ''}`}
                      onClick={() => void handleDeleteRoom(r)}
                      title="移除直播间"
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
