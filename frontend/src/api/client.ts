export type NavTab = 'monitor' | 'sessions' | 'clips' | 'publish' | 'assets';

export interface SessionItem {
  id: string;
  title: string;
  source_url?: string;
  duration_sec?: number;
  status: string;
  progress_msg?: string;
  product_id?: string;
  clip_count?: number;
  created_at?: string;
}

export interface TranscriptSegment {
  id: number;
  start: number;
  end: number;
  text: string;
}

export interface CaptionToken {
  text: string;
  highlight: boolean;
  startFrame: number;
  endFrame: number;
}

export interface CaptionItem {
  text: string;
  start_sec?: number;
  end_sec?: number;
  startFrame?: number;
  endFrame?: number;
  tokens?: CaptionToken[];
}

export interface ScoreDetail {
  score: number;
  hook_3s: number;
  proof: number;
  human_feel: number;
  cta_clarity: number;
  bottleneck: string;
  stage_hint: string;
}

export interface ClipItem {
  id: string;
  session_id?: string;
  title: string;
  video_url: string;
  poster_url: string;
  duration_sec: number;
  start_sec: number;
  end_sec: number;
  score: number;
  score_detail?: ScoreDetail | null;
  selling_angle: string;
  hook_text: string;
  badge_text: string;
  cta_text: string;
  vision_mode: string;
  risk_words: string[];
  captions: CaptionItem[];
  status: string;
  parent_clip_id?: string | null;
  review_status: 'pending' | 'basket' | 'archived' | string;
  product_id?: string;
  ad_titles?: string[];
  variant_style?: string;
  mirror_horizontal?: boolean;
  has_prev_version?: boolean;
  updated_at?: number;
}

export interface ProductItem {
  id: string;
  spu_code: string;
  name: string;
  price_rmb: number;
  category: string;
  selling_points: string;
  created_at?: string;
}

export interface LiveRoomItem {
  id: string;
  name: string;
  room_url: string;
  spu_id?: string;
  status: string;
  segment_sec: number;
  clip_dur_mode?: string;
  last_check_msg?: string;
  created_at?: string;
}

export interface PublishBatchItem {
  id: string;
  name: string;
  channel: string;
  clip_ids_json: string;
  zip_url: string;
  export_dir: string;
  clip_count: number;
  created_at: string;
}

export interface LexiconItem {
  id: string;
  kind: 'typo' | 'risk_word' | string;
  source_term: string;
  target_term?: string;
  created_at?: string;
}

export interface AnchorItem {
  id: string;
  name: string;
  style?: string;
  status?: string;
  preview_url: string;
  bg_preview_url?: string;
}

export interface LedgerRecord {
  id: string;
  action: string;
  clip_id?: string;
  cost: number;
  detail: string;
  created_at: string;
}

export interface HealthInfo {
  status: string;
  service: string;
  version: string;
  llm_configured: boolean;
  llm_provider: string;
  asr_provider: 'mlx_whisper' | 'faster_whisper' | 'openai' | string;
  asr_ready: boolean;
  asr_hint: string;
  ffmpeg_ok: boolean;
  remotion_ready: boolean;
}

export interface JianyingExportResult {
  clip_id: string;
  mode?: 'local_imported' | 'zip_download' | string;
  draft_name?: string;
  local_draft_dir?: string | null;
  zip_url: string;
  srt_url?: string | null;
  used_clean_source?: boolean;
  message?: string;
}

export interface PolishResult {
  hook_text: string;
  badge_text: string;
  cta_text: string;
  reason: string;
  model: string;
  mode?: 'llm' | 'fallback';
}

export type RegenTitlesResult = ClipItem & {
  titles_mode?: 'llm' | 'fallback';
};

export interface LedgerSummary {
  balance: number;
  unit: string;
  records: LedgerRecord[];
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchHealth(): Promise<HealthInfo> {
  return requestJson<HealthInfo>('/api/health');
}

export async function fetchSessions(): Promise<SessionItem[]> {
  const data = await requestJson<{ sessions?: SessionItem[] }>('/api/sessions');
  return data.sessions || [];
}

export function uploadSession(
  file: File,
  onProgress?: (percent: number) => void
): Promise<SessionItem> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/sessions/upload');
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as SessionItem);
        } catch {
          reject(new Error('响应解析失败'));
        }
      } else {
        reject(new Error(xhr.responseText || `上传失败 (${xhr.status})`));
      }
    };
    xhr.onerror = () => reject(new Error('网络错误，上传失败'));
    const formData = new FormData();
    formData.append('file', file);
    formData.append('title', file.name.replace(/\.[^.]+$/, ''));
    xhr.send(formData);
  });
}

export async function fetchSessionTranscript(sessionId: string): Promise<TranscriptSegment[]> {
  const data = await requestJson<{ segments?: TranscriptSegment[] }>(
    `/api/sessions/${encodeURIComponent(sessionId)}/transcript`
  );
  return data.segments || [];
}

export async function manualCutClip(
  sessionId: string,
  payload: {
    start_sec: number;
    end_sec: number;
    title: string;
    hook_text: string;
    badge_text: string;
    product_id: string;
  }
): Promise<ClipItem> {
  return requestJson<ClipItem>(`/api/sessions/${encodeURIComponent(sessionId)}/cut`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchSessionClips(
  sessionId: string
): Promise<{ clips: ClipItem[]; trashedCount: number }> {
  const data = await requestJson<{ clips?: ClipItem[]; trashed_count?: number }>(
    `/api/sessions/${encodeURIComponent(sessionId)}/clips`
  );
  return { clips: data.clips || [], trashedCount: data.trashed_count || 0 };
}

export async function fetchGlobalBasketClips(): Promise<ClipItem[]> {
  const data = await requestJson<{ clips?: ClipItem[] }>('/api/clips/basket');
  return data.clips || [];
}

export async function patchClip(
  clipId: string,
  payload: { review_status?: string; product_id?: string; ad_titles?: string[] }
): Promise<ClipItem> {
  return requestJson<ClipItem>(`/api/clips/${encodeURIComponent(clipId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function batchAddBasket(
  sessionId: string
): Promise<{ updated: number; clip_ids: string[]; previous_statuses: Record<string, string> }> {
  return requestJson('/api/clips/batch-basket', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
  });
}

export async function fixClipRisk(clipId: string): Promise<ClipItem> {
  return requestJson<ClipItem>(`/api/clips/${encodeURIComponent(clipId)}/fix-risk`, {
    method: 'POST',
  });
}

export async function regenClipTitles(clipId: string): Promise<RegenTitlesResult> {
  return requestJson<RegenTitlesResult>(`/api/clips/${encodeURIComponent(clipId)}/generate-titles`, {
    method: 'POST',
  });
}

export async function rerenderClip(
  clipId: string,
  payload: {
    hook_text: string;
    badge_text: string;
    cta_text: string;
    captions: CaptionItem[];
    mirror_horizontal?: boolean;
  }
): Promise<ClipItem> {
  return requestJson<ClipItem>(`/api/clips/${encodeURIComponent(clipId)}/rerender`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fissionClip(
  clipId: string
): Promise<{ parent_clip_id: string; children: ClipItem[] }> {
  return requestJson<{ parent_clip_id: string; children: ClipItem[] }>(
    `/api/clips/${encodeURIComponent(clipId)}/fission`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ count: 3 }),
    }
  );
}

export async function fetchProducts(): Promise<ProductItem[]> {
  const data = await requestJson<{ products?: ProductItem[] }>('/api/products');
  return data.products || [];
}

export async function createProduct(payload: Omit<ProductItem, 'id' | 'created_at'>): Promise<ProductItem> {
  return requestJson<ProductItem>('/api/products', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function deleteProduct(id: string): Promise<void> {
  await requestJson(`/api/products/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function fetchRooms(): Promise<LiveRoomItem[]> {
  const data = await requestJson<{ rooms?: LiveRoomItem[] }>('/api/rooms');
  return data.rooms || [];
}

export async function createRoom(payload: {
  name?: string;
  room_url: string;
  spu_id?: string;
  segment_sec?: number;
  clip_dur_mode?: string;
  auto_start?: boolean;
}): Promise<LiveRoomItem> {
  return requestJson<LiveRoomItem>('/api/rooms', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function deleteRoom(id: string): Promise<void> {
  await requestJson(`/api/rooms/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function probeRoom(id: string): Promise<{ ok: boolean; is_live: boolean; message: string }> {
  return requestJson(`/api/rooms/${encodeURIComponent(id)}/probe`, { method: 'POST' });
}

export async function startRoomMonitor(id: string): Promise<void> {
  await requestJson(`/api/rooms/${encodeURIComponent(id)}/start`, { method: 'POST' });
}

export async function stopRoomMonitor(id: string): Promise<void> {
  await requestJson(`/api/rooms/${encodeURIComponent(id)}/stop`, { method: 'POST' });
}

export async function flushRoomSegment(id: string): Promise<void> {
  await requestJson(`/api/rooms/${encodeURIComponent(id)}/flush`, { method: 'POST' });
}

export async function fetchPublishBatches(): Promise<PublishBatchItem[]> {
  const data = await requestJson<{ batches?: PublishBatchItem[] }>('/api/publish/batches');
  return data.batches || [];
}

export async function packQianchuanBundle(payload: {
  batch_name: string;
  clip_ids: string[];
}): Promise<PublishBatchItem> {
  return requestJson<PublishBatchItem>('/api/publish/qianchuan-pack', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function exportJianyingDraft(clipId: string): Promise<JianyingExportResult> {
  return requestJson<JianyingExportResult>(`/api/clips/${encodeURIComponent(clipId)}/jianying-draft`, {
    method: 'POST',
  });
}

export async function deleteClip(
  clipId: string
): Promise<{ status: string; id: string; previous_statuses: Record<string, string> }> {
  return requestJson(`/api/clips/${encodeURIComponent(clipId)}`, { method: 'DELETE' });
}

export async function batchDeleteClips(
  clipIds: string[]
): Promise<{ deleted: number; previous_statuses: Record<string, string> }> {
  return requestJson('/api/clips/batch-delete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ clip_ids: clipIds }),
  });
}

export async function restoreClips(
  previousStatuses: Record<string, string>
): Promise<{ restored: number }> {
  return requestJson('/api/clips/restore', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ previous_statuses: previousStatuses }),
  });
}

export async function purgeClip(clipId: string): Promise<void> {
  await requestJson(`/api/clips/${encodeURIComponent(clipId)}/purge`, { method: 'DELETE' });
}

export async function emptyTrash(): Promise<{ purged: number }> {
  return requestJson('/api/clips/empty-trash', { method: 'POST' });
}

export async function undoRerenderClip(clipId: string): Promise<ClipItem> {
  return requestJson(`/api/clips/${encodeURIComponent(clipId)}/undo-rerender`, { method: 'POST' });
}

export async function polishClipAdvisor(payload: {
  clip_id: string;
  angle?: 'auto' | 'pain' | 'price' | 'proof';
  current_hook?: string;
  current_badge?: string;
  current_cta?: string;
}): Promise<PolishResult> {
  return requestJson<PolishResult>('/api/advisor/polish-clip', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function draftCutAdvisor(payload: {
  session_id: string;
  start_sec: number;
  end_sec: number;
}): Promise<{ title: string; hook_text: string; badge_text: string; product_id: string; reason: string }> {
  return requestJson('/api/advisor/draft-cut', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function batchUpdateClipStatus(
  clipIds: string[],
  reviewStatus: 'basket' | 'pending'
): Promise<{ updated: number }> {
  return requestJson<{ updated: number }>('/api/clips/batch-status', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ clip_ids: clipIds, review_status: reviewStatus }),
  });
}

export async function deleteSession(sessionId: string): Promise<void> {
  await requestJson(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
}

export async function deletePublishBatch(batchId: string): Promise<void> {
  await requestJson(`/api/publish/batches/${encodeURIComponent(batchId)}`, { method: 'DELETE' });
}

export async function fetchLexicon(): Promise<LexiconItem[]> {
  const data = await requestJson<{ items?: LexiconItem[] }>('/api/lexicon');
  return data.items || [];
}

export async function createLexicon(payload: {
  kind: string;
  source_term: string;
  target_term: string;
}): Promise<LexiconItem> {
  return requestJson<LexiconItem>('/api/lexicon', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function deleteLexicon(id: string): Promise<void> {
  await requestJson(`/api/lexicon/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function fetchAnchors(): Promise<AnchorItem[]> {
  const data = await requestJson<{ anchors?: AnchorItem[] }>('/api/anchors');
  return data.anchors || [];
}

export async function fetchLedger(): Promise<LedgerSummary> {
  const data = await requestJson<Partial<LedgerSummary>>('/api/ledger');
  return {
    balance: typeof data.balance === 'number' ? data.balance : 1000,
    unit: data.unit || 'Token',
    records: Array.isArray(data.records) ? data.records : [],
  };
}
