import axios from 'axios'
import type { QualityFilter } from './dataQuality'
import type { Session, Message, SearchResult, PaginatedResponse } from './types'

export async function authorizedFetch(path: `/api/${string}`, options: RequestInit = {}) {
  const headers = new Headers(options.headers)
  const token = localStorage.getItem('access_token')
  if (token) headers.set('Authorization', 'Bearer ' + token)
  const result = await fetch(path, {...options, headers})
  if (result.status === 401) {
    localStorage.removeItem('access_token')
    localStorage.removeItem('refresh_token')
    window.dispatchEvent(new Event('auth:unauthorized'))
  }
  return result
}

const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

// 请求拦截器：自动带上 token
api.interceptors.request.use(config => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截器：处理 401 退出登录
api.interceptors.response.use(
  response => response,
  error => {
    if (error.response?.status === 401) {
      // Token 过期或无效，清除并派发事件（AuthContext 会监听）
      localStorage.removeItem('access_token')
      localStorage.removeItem('refresh_token')
      window.dispatchEvent(new Event('auth:unauthorized'))
    }
    return Promise.reject(error)
  }
)

export async function runRetrievalDemo(k: number): Promise<unknown> {
  const { data } = await api.post('/admin/retrieval-eval/demo', null, { params: { k } })
  return data
}

// 会话相关
export async function getSessions(params: {
  page?: number
  page_size?: number
  search?: string
  session_type?: 'all' | 'private' | 'chatroom'  // 新参数：会话类型
  exclude_chatroom?: boolean  // 是否排除群聊（默认true）
}): Promise<PaginatedResponse<Session>> {
  const { data } = await api.get('/chats/sessions', { params })
  return data
}

export async function getSession(sessionId: string): Promise<Session> {
  const { data } = await api.get(`/chats/sessions/${encodeURIComponent(sessionId)}`)
  return data
}

// 聊天历史
export async function getChatHistory(
  sessionId: string,
  params: {
    page?: number
    page_size?: number
    before_time?: number
    after_time?: number
    msg_type?: number
  }
): Promise<PaginatedResponse<Message>> {
  const { data } = await api.get(`/chats/history/${encodeURIComponent(sessionId)}`, { params })
  return data
}

// 消息上下文（搜索跳转定位用）
export async function getMessageContext(
  messageId: number,
  contextSize: number = 25
): Promise<{
  target_message_id: number
  session_id: string
  items: Message[]
  total: number
}> {
  const { data } = await api.get(`/chats/context/${messageId}`, {
    params: { context_size: contextSize }
  })
  return data
}

// 搜索相关
export async function searchMessages(params: {
  q: string
  page?: number
  page_size?: number
  session_id?: string
  start_time?: number
  end_time?: number
}): Promise<{
  items: SearchResult[]
  total: number
  query: string
  page: number
  page_size: number
  has_more: boolean
}> {
  const { data } = await api.get('/search/messages', { params })
  return data
}

export async function searchSessions(q: string, limit = 10): Promise<{
  session_id: string
  display_name: string
  is_chatroom: boolean
  message_count: number
}[]> {
  const { data } = await api.get('/search/sessions', { params: { q, limit } })
  return data
}

// 后台管理相关
export interface StagingConversation {
  id: number
  session_id: string
  original_text: string
  cleaned_text: string
  conversation_json: Array<{ role: string; content: string; sender_name?: string; msg_id: number; timestamp: number }>
  auto_question?: string
  auto_answer?: string
  human_question?: string
  human_answer?: string
  auto_category?: string
  human_category?: string
  auto_quality_score?: number
  auto_flags?: Record<string, any>
  human_notes?: string
  status: string
  start_time: number
  end_time: number
  source_message_ids: number[]
  created_at?: string
}

export interface AdminStats {
  raw_chats: {
    total: number
    pending: number
    approved: number
    rejected: number
  }
  sessions: {
    total: number
    processed: number
    unprocessed: number
  }
  staging_conversations: {
    total: number
    pending: number
    approved: number
    rejected: number
  }
}

export async function getAdminStats(): Promise<AdminStats> {
  const { data } = await api.get('/admin/stats')
  return data
}

export type CleaningMetrics = Record<string, number>

export async function preprocessSessions(params: {
  preview?: boolean
  session_ids?: string[]
  window_seconds?: number
  limit?: number
  process_all?: boolean
}): Promise<{ total_created: number; failed: number; metrics: CleaningMetrics; results: Array<{ session_id: string; created?: number; error?: string }>; processed: number; total: number; has_more: boolean }> {
  const timeout = params.process_all ? 300000 : 30000
  const { data } = await api.post('/admin/preprocess', params, { timeout })
  return data
}

export type AnnotationTier = 'unscored' | 'high' | 'review' | 'exclude' | 'failed'
export type AnnotationQueue = {
  model: string | null
  configured: boolean
  version: string
  counts: Partial<Record<AnnotationTier, number>>
  ids: number[]
  retry_ids: number[]
}
export interface AnnotationUsage {
  prompt_tokens: number
  completion_tokens: number
  attempts: number
  estimated_cost: number | null
  incomplete: boolean
}

export async function getAnnotationQueue(limit: number): Promise<AnnotationQueue> {
  const { data } = await api.get('/admin/annotations/queue', { params: { limit } })
  return data
}

export async function annotateStaging(id: number): Promise<{
  state: 'scored' | 'cached' | 'skipped' | 'failed'
  usage: AnnotationUsage
  error?: string
}> {
  const { data } = await api.post('/admin/annotations/' + id, null, { timeout: 75000 })
  return data
}

export async function getStagingConversations(params: Partial<QualityFilter> & {
  tier?: AnnotationTier
  status?: string
  session_id?: string
  category?: string
  min_quality?: number
  page?: number
  page_size?: number
}): Promise<{ total: number; page: number; page_size: number; items: StagingConversation[] }> {
  const { data } = await api.get('/admin/staging/list', { params })
  return data
}

export async function getStagingDetail(stagingId: number): Promise<{
  staging: StagingConversation
  original_messages: Array<{
    id: number
    sender_name?: string
    content: string
    clean_content?: string
    timestamp: number
    msg_type: number
    is_sender: boolean
    status: string
    auto_category?: string
  }>
}> {
  const { data } = await api.get(`/admin/staging/${stagingId}`)
  return data
}

export async function updateStaging(stagingId: number, params: {
  cleaned_text?: string
  human_question?: string
  human_answer?: string
  human_category?: string
  human_notes?: string
}): Promise<{ success: boolean; message: string }> {
  const { data } = await api.put(`/admin/staging/${stagingId}`, params)
  return data
}

export async function approveStaging(stagingId: number, category?: string, trainingAllowed = false): Promise<{ success: boolean; message: string }> {
  const { data } = await api.post(`/admin/staging/${stagingId}/approve`, null, { params: { category, training_allowed: trainingAllowed } })
  return data
}

export async function rejectStaging(stagingId: number, notes?: string): Promise<{ success: boolean; message: string }> {
  const { data } = await api.post(`/admin/staging/${stagingId}/reject`, null, { params: { notes } })
  return data
}

export async function batchActionStaging(params: {
  staging_ids: number[]
  action: 'approve' | 'reject' | 'delete'
  category?: string
  notes?: string
}): Promise<{ success: boolean; updated: number; deleted: number }> {
  const { data } = await api.post('/admin/staging/batch', params)
  return data
}

export async function mergeMessages(messageIds: number[]): Promise<{ success: boolean; staging_id: number; message: string }> {
  const { data } = await api.post('/admin/messages/merge', { message_ids: messageIds })
  return data
}

export async function bulkFilter(params: {
  keyword: string
  action: 'reject' | 'approve'
  session_ids?: string[]
}): Promise<{ success: boolean; updated: number; keyword: string }> {
  const { data } = await api.post('/admin/bulk-filter', params)
  return data
}

export async function publishStaging(stagingId: number): Promise<{ success: boolean; message: string }> {
  const { data } = await api.post(`/admin/staging/${stagingId}/publish`)
  return data
}

export async function cleanOldData(): Promise<{ success: boolean; deleted_old_time: number; deleted_chatroom: number; total_deleted: number; message: string }> {
  const { data } = await api.post('/admin/clean-old-data')
  return data
}

// 知识库相关
export async function buildKnowledgeFromLabeled(clearExisting: boolean = true): Promise<{
  success: boolean
  message: string
  stats: {
    total_approved: number
    chunks_created: number
    deleted_old: number
  }
}> {
  const { data } = await api.post('/knowledge/build-from-labeled', null, {
    params: { clear_existing: clearExisting }
  })
  return data
}

export async function getKnowledgeStats(): Promise<{
  total_chunks: number
  total_sessions: number
  sessions_with_chunks: number
  avg_chunks_per_session: number
}> {
  const { data } = await api.get('/knowledge/stats')
  return data
}

// 已标注数据导出相关
export async function previewLabeledExport(config: {
  format?: string
  include_system_prompt?: boolean
  categories?: string[]
}, limit: number = 10): Promise<{
  preview: any[]
  statistics: {
    total: number
    previewed?: number
    by_category?: Record<string, number>
    message?: string
  }
  config: any
}> {
  const { data } = await api.post('/export/labeled/preview', config, {
    params: { limit }
  })
  return data
}

export async function exportLabeledDataset(config: {
  format?: string
  include_system_prompt?: boolean
  categories?: string[]
}): Promise<Blob> {
  const response = await api.post('/export/labeled/dataset', config, {
    responseType: 'blob'
  })
  return response.data
}


// ==================== 素材库相关 ====================

import type { Material } from './types'

/** 检查 TOS 配置状态 */
export async function getMaterialsStatus(): Promise<{ configured: boolean; message: string }> {
  const { data } = await api.get('/materials/status')
  return data
}

/** 获取素材列表 */
export async function getMaterials(params: {
  page?: number
  page_size?: number
  category?: string
  search?: string
  tag?: string
  folder_id?: number | null
  all_folders?: boolean
  unbound_only?: boolean
}): Promise<{ items: Material[]; total: number; page: number; page_size: number; has_more: boolean }> {
  const { data } = await api.get('/materials/list', { params })
  return data
}

/** 获取预签名上传 URL */
export async function getPresignedUploadUrl(params: {
  filename: string
  content_type: string
  category: string
}): Promise<{ upload_url: string; object_key: string; expires_in: number }> {
  const { data } = await api.get('/materials/upload/presigned-url', { params })
  return data
}

/** 前端直传 OSS 成功后，记录元数据到数据库 */
export async function recordMaterialUpload(payload: {
  filename: string
  stored_name: string
  file_size: number
  file_type: string
  category: string
  title?: string
  description?: string
  tags?: string[]
  uploaded_by?: string
  oss_key: string
  folder_id?: number | null
  student_id?: number | null
}): Promise<Material> {
  const { data } = await api.post('/materials/upload', payload)
  return data
}

/** 获取素材预览 URL */
export async function getMaterialPreviewUrl(materialId: number): Promise<{ url: string; filename: string; file_type: string; expires_in: number }> {
  const { data } = await api.get(`/materials/${materialId}/preview`)
  return data
}

/** 获取素材下载 URL（含下载计数） */
export async function getMaterialDownloadUrl(materialId: number): Promise<{ url: string; filename: string; file_type: string; expires_in: number }> {
  const { data } = await api.get(`/materials/${materialId}/download`)
  return data
}

/** 更新素材信息 */
export async function updateMaterial(materialId: number, payload: {
  filename?: string
  title?: string
  description?: string
  remark?: string
  tags?: string[]
  category?: string
}): Promise<Material> {
  const { data } = await api.put(`/materials/${materialId}`, payload)
  return data
}

/** 移动素材到文件夹或根目录 */
export async function moveMaterial(materialId: number, folderId: number | null): Promise<Material> {
  const { data } = await api.put(`/materials/${materialId}/move`, { folder_id: folderId })
  return data
}

/** 删除素材 */
export async function deleteMaterial(materialId: number): Promise<{ message: string; id: number }> {
  const { data } = await api.delete(`/materials/${materialId}`)
  return data
}

/** 一键打码（返回新生成的素材记录） */
export async function maskMaterial(materialId: number): Promise<Material> {
  const { data } = await api.post(`/materials/${materialId}/mask`)
  return data
}

/** 手动打码：传入笔刷绘制的 mask 图片 (PNG Blob) */
export async function manualMaskMaterial(materialId: number, maskBlob: Blob): Promise<Material> {
  const formData = new FormData()
  formData.append('mask', maskBlob, 'mask.png')
  const { data } = await api.post(`/materials/${materialId}/mask/manual`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000,
  })
  return data
}

export async function getMaterialStats(): Promise<{
  total: number
  course_count: number
  report_count: number
  total_size_bytes: number
  total_downloads: number
  tos_configured: boolean
}> {
  const { data } = await api.get('/materials/stats/summary')
  return data
}

/** 获取所有已使用的标签及计数 */
export async function getMaterialTags(category?: string): Promise<{ name: string; count: number }[]> {
  const params: Record<string, any> = {}
  if (category) params.category = category
  const { data } = await api.get('/materials/tags', { params })
  return data
}

/** 批量添加/移除标签 */
export async function batchUpdateTags(payload: {
  material_ids: number[]
  add_tags?: string[]
  remove_tags?: string[]
}): Promise<{ updated: number; message: string }> {
  const { data } = await api.post('/materials/batch-tag', payload)
  return data
}

/** 代理上传：通过后端中转上传文件到 TOS（绕过 CORS） */
export async function proxyUploadMaterial(
  file: File,
  category: string = 'course',
  title?: string,
  folderId?: number | null,
  studentId?: number | null,
): Promise<Material> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('category', category)
  if (title) formData.append('title', title)
  if (folderId != null) formData.append('folder_id', String(folderId))
  if (studentId != null) formData.append('student_id', String(studentId))
  const { data } = await api.post('/materials/upload/proxy', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000, // 大文件给 2 分钟
  })
  return data
}

/** 预览素材导出为 RAG 知识库的统计信息 */
export async function previewMaterialsRag(category: string = 'report'): Promise<{
  total_materials: number
  tagged_materials: number
  untagged_materials: number
  total_tags: number
  total_rows: number
  tag_stats: { tag: string; material_count: number; question_count: number; sample_questions: string[] }[]
}> {
  const { data } = await api.get('/materials/export/rag/preview', { params: { category } })
  return data
}

/** 下载素材导出的 RAG 知识库 CSV（同时上传到 TOS） */
export async function exportMaterialsRag(category: string = 'report', maxPerTag: number = 5): Promise<{ blob: Blob; tosKey: string }> {
  const response = await api.get('/materials/export/rag', {
    params: { category, max_per_tag: maxPerTag, upload_tos: true },
    responseType: 'blob',
  })
  const tosKey = response.headers['x-tos-key'] || ''
  return { blob: response.data, tosKey }
}

// ==================== 文件夹管理 ====================

export interface FolderData {
  id: number
  name: string
  category: string
  parent_folder_id: number | null
  file_count: number
  subfolder_count: number
  created_at: string
}

/** 获取文件夹列表 */
export async function getFolders(category?: string, parentFolderId?: number | null): Promise<FolderData[]> {
  const params: Record<string, any> = {}
  if (category) params.category = category
  if (parentFolderId != null) params.parent_folder_id = parentFolderId
  const { data } = await api.get('/materials/folders/list', { params })
  return data
}

/** 创建文件夹 */
export async function createFolder(name: string, category: string = 'report', parentFolderId?: number | null): Promise<FolderData> {
  const payload: Record<string, any> = { name, category }
  if (parentFolderId != null) payload.parent_folder_id = parentFolderId
  const { data } = await api.post('/materials/folder', payload)
  return data
}

/** 重命名文件夹 */
export async function renameFolder(folderId: number, name: string): Promise<FolderData> {
  const { data } = await api.put(`/materials/folder/${folderId}`, { name })
  return data
}

/** 删除文件夹（级联删除内部文件） */
export async function deleteFolder(folderId: number): Promise<{ message: string; folder_id: number; deleted_files: number }> {
  const { data } = await api.delete(`/materials/folder/${folderId}`)
  return data
}

// ==================== 学生管理 ====================

export interface StudentData {
  id: number
  name: string
  channel: string
  job_title: string | null
  pre_salary: string | null
  post_salary: string | null
  bday: string | null
  city: string | null
  education: string | null
  graduation_cohort: string | null
  enroll_date: string | null
  graduation_date: string | null
  phone: string | null
  douyin_order: string | null
  class_name: string | null
  main_report_material_id: number | null
  main_report_material: {
    id: number
    filename: string
    title: string | null
    file_type: string | null
    category: string | null
    oss_key: string | null
    created_at: string | null
  } | null
  report_materials: {
    id: number
    filename: string
    title: string | null
    file_type: string | null
    category: string | null
    oss_key: string | null
    is_primary: boolean
    created_at: string | null
  }[]
  status: string
  created_at: string
  updated_at: string | null
}

export interface StudentListResponse {
  items: StudentData[]
  total: number
  page: number
  page_size: number
  has_more: boolean
}

export async function getStudents(params: {
  page?: number
  page_size?: number
  search?: string
  class_name?: string
  status?: string
  channel?: string
}): Promise<StudentListResponse> {
  const { data } = await api.get('/students/list', { params })
  return data
}

export async function getStudent(id: number): Promise<StudentData> {
  const { data } = await api.get(`/students/${id}`)
  return data
}

export async function createStudent(payload: Partial<StudentData>): Promise<StudentData> {
  const { data } = await api.post('/students/', payload)
  return data
}

export async function updateStudent(id: number, payload: Partial<StudentData>): Promise<StudentData> {
  const { data } = await api.put(`/students/${id}`, payload)
  return data
}

export async function bindStudentMainReport(studentId: number, materialId: number): Promise<StudentData> {
  const { data } = await api.put(`/students/${studentId}/main-report`, { material_id: materialId })
  return data
}

export async function unbindStudentMainReport(studentId: number): Promise<StudentData> {
  const { data } = await api.delete(`/students/${studentId}/main-report`)
  return data
}

export async function addStudentReport(studentId: number, materialId: number, isPrimary: boolean = false): Promise<StudentData> {
  const { data } = await api.post(`/students/${studentId}/reports`, { material_id: materialId, is_primary: isPrimary })
  return data
}

export async function removeStudentReport(studentId: number, materialId: number): Promise<StudentData> {
  const { data } = await api.delete(`/students/${studentId}/reports/${materialId}`)
  return data
}

export async function setStudentPrimaryReport(studentId: number, materialId: number): Promise<StudentData> {
  const { data } = await api.put(`/students/${studentId}/reports/${materialId}/primary`)
  return data
}

export async function deleteStudent(id: number): Promise<void> {
  await api.delete(`/students/${id}`)
}

/** AI 图片识别导入：上传图片，返回识别结果供确认 */
export async function aiImportStudents(file: File): Promise<{
  students: Partial<StudentData>[]
  count: number
  raw_text: string
}> {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await api.post('/students/import/ai', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 60000, // AI 识别可能需要较长时间
  })
  return data
}

/** 批量导入学生（确认后入库） */
export async function importStudents(students: Partial<StudentData>[]): Promise<{
  detail: string
  count: number
}> {
  const { data } = await api.post('/students/import', students)
  return data
}

// ==================== 知识提炼（Extractor） ====================

export interface KnowledgeArticleData {
  id: number
  scene: string
  scene_category: string | null
  customer_says: string | null
  recommended_response: string | null
  key_points: string[] | null
  source_chunk_id: number | null
  source_session_id: string | null
  source_type: string | null
  confidence: number
  is_verified: boolean
  created_at: string | null
}

export interface ExtractorStats {
  total_articles: number
  verified_articles: number
  unverified_articles: number
  avg_confidence: number
  by_category: Record<string, number>
}

/** 触发知识提炼（后台异步执行） */
export async function triggerExtraction(source: string = 'both'): Promise<{
  message: string
  source: string
  status: string
}> {
  const { data } = await api.post('/extractor/extract', { source })
  return data
}

/** 获取提炼的知识条目列表 */
export async function getArticles(params: {
  category?: string
  verified?: boolean
  skip?: number
  limit?: number
}): Promise<KnowledgeArticleData[]> {
  const { data } = await api.get('/extractor/articles', { params })
  return data
}

/** 更新知识条目 */
export async function updateArticle(articleId: number, payload: {
  scene?: string
  scene_category?: string
  customer_says?: string
  recommended_response?: string
  key_points?: string[]
  is_verified?: boolean
}): Promise<KnowledgeArticleData> {
  const { data } = await api.put(`/extractor/articles/${articleId}`, payload)
  return data
}

/** 删除知识条目 */
export async function deleteArticle(articleId: number): Promise<{ message: string }> {
  const { data } = await api.delete(`/extractor/articles/${articleId}`)
  return data
}

/** 获取提炼统计信息 */
export async function getExtractorStats(): Promise<ExtractorStats> {
  const { data } = await api.get('/extractor/stats')
  return data
}

// ==================== AI 考核 ====================

export interface QuizQuestion {
  id: number
  question: string
  reference_answer: string
  category: string
  difficulty: string
}

export interface QuizData {
  id: number
  title: string
  category: string
  question_count: number
  questions: QuizQuestion[]
  status: string
  attempt_count?: number
  created_at: string | null
}

export interface QuizAttemptData {
  id: number
  quiz_id: number
  quiz_title: string | null
  quiz_category?: string | null
  questions?: QuizQuestion[]
  user_answers: { question_id: number; answer: string }[] | null
  ai_evaluation: { question_id: number; score: number; feedback: string; is_reasonable: boolean }[] | null
  ai_total_score: number | null
  human_score: number | null
  human_feedback: string | null
  status: string
  created_at: string | null
  submitted_at: string | null
  graded_at: string | null
}

export async function generateQuiz(params: {
  category?: string
  count?: number
  title?: string
}): Promise<{ id: number; title: string; category: string; question_count: number; questions: QuizQuestion[] }> {
  const { data } = await api.post('/quiz/generate', params, { timeout: 60000 })
  return data
}

export async function getQuizList(params?: {
  category?: string
  skip?: number
  limit?: number
}): Promise<{ total: number; items: QuizData[] }> {
  const { data } = await api.get('/quiz/list', { params })
  return data
}

export async function getQuiz(quizId: number): Promise<QuizData> {
  const { data } = await api.get(`/quiz/${quizId}`)
  return data
}

export async function deleteQuiz(quizId: number): Promise<{ message: string }> {
  const { data } = await api.delete(`/quiz/${quizId}`)
  return data
}

export async function startQuizAttempt(quizId: number): Promise<{ attempt_id: number }> {
  const { data } = await api.post(`/quiz/${quizId}/start`)
  return data
}

export async function submitQuizAnswers(attemptId: number, answers: { question_id: number; answer: string }[]): Promise<{ message: string; attempt_id: number }> {
  const { data } = await api.post(`/quiz/attempt/${attemptId}/submit`, { answers })
  return data
}

export async function aiGradeAttempt(attemptId: number): Promise<{
  attempt_id: number
  evaluations: { question_id: number; score: number; feedback: string; is_reasonable: boolean }[]
  ai_total_score: number
}> {
  const { data } = await api.post(`/quiz/attempt/${attemptId}/ai-grade`, null, { timeout: 60000 })
  return data
}

export async function humanReviewAttempt(attemptId: number, params: {
  human_score: number
  human_feedback: string
}): Promise<{ attempt_id: number; human_score: number }> {
  const { data } = await api.put(`/quiz/attempt/${attemptId}/human-review`, params)
  return data
}

export async function getQuizAttempt(attemptId: number): Promise<QuizAttemptData> {
  const { data } = await api.get(`/quiz/attempt/${attemptId}`)
  return data
}

export async function getQuizAttempts(params?: {
  quiz_id?: number
  status?: string
  skip?: number
  limit?: number
}): Promise<{ total: number; items: QuizAttemptData[] }> {
  const { data } = await api.get('/quiz/attempts/list', { params })
  return data
}

// ==================== 电商数据中心 ====================

export interface EcDashboard {
  gmv_total: number
  gmv_7d: number
  orders_total: number
  order_status: Record<string, number>
  products_on: number
  customers: number
  wxid_linked_customers: number
  followups_open: number
  followups_overdue: number
  invoices_pending: number
  cross_border_orders: number
  cross_border_ratio: number
  refund_ratio: number
}

export interface EcProduct {
  id: number
  sku: string
  name: string
  category: string | null
  price: number
  cost: number
  stock: number
  sales_count: number
  platform: string | null
  shop_name: string | null
  is_cross_border: boolean
  hs_code: string | null
  description: string | null
  status: string
  updated_at: string | null
}

export interface EcOrderItem {
  id: number
  sku: string | null
  product_name: string | null
  qty: number
  unit_price: number
}

export interface EcOrder {
  id: number
  order_no: string
  platform: string | null
  platform_order_no: string | null
  customer_id: number | null
  customer_name: string | null
  session_id: string | null
  total_amount: number
  discount_amount: number
  shipping_fee: number
  tax_fee: number
  paid_amount: number
  payment_method: string | null
  status: string
  courier: string | null
  tracking_no: string | null
  is_cross_border: boolean
  customs_status: string | null
  invoice_required: boolean
  source: string | null
  remark: string | null
  ordered_at: string | null
  paid_at: string | null
  shipped_at: string | null
  completed_at: string | null
  items?: EcOrderItem[]
}

export interface EcInvoice {
  id: number
  invoice_no: string | null
  order_id: number
  order_no: string | null
  customer_id: number | null
  customer_name: string | null
  title: string | null
  tax_no: string | null
  invoice_type: string
  amount: number
  status: string
  applied_at: string | null
  issued_at: string | null
  remark: string | null
}

export interface EcFollowup {
  id: number
  customer_id: number
  customer_name: string | null
  order_id: number | null
  order_no: string | null
  stage: string
  title: string | null
  content: string | null
  assignee: string | null
  status: string
  next_action_at: string | null
  done_at: string | null
  created_at: string | null
}

export interface EcCustomer {
  id: number
  wxid: string | null
  nickname: string | null
  city: string | null
  gender: string | null
  source: string | null
  vip_level: string | null
  tags: string[]
  phone_masked: string | null
  total_spent: number
  order_count: number
  remark: string | null
  created_at: string | null
  recent_orders?: EcOrder[]
  found?: boolean
}

export interface EcPage<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export async function getEcDashboard(): Promise<EcDashboard> {
  const { data } = await api.get('/ecommerce/dashboard')
  return data
}

export async function getEcProducts(params: {
  search?: string; category?: string; platform?: string; status?: string;
  cross_border?: boolean; page?: number; page_size?: number
}): Promise<EcPage<EcProduct>> {
  const { data } = await api.get('/ecommerce/products', { params })
  return data
}

export async function getEcProductFacets(): Promise<{ categories: string[]; platforms: string[] }> {
  const { data } = await api.get('/ecommerce/products/facets')
  return data
}

export async function createEcProduct(body: {
  sku: string; name: string; category?: string; price?: number; cost?: number; stock?: number;
  platform?: string; shop_name?: string; is_cross_border?: boolean; hs_code?: string;
  description?: string; status?: string
}): Promise<EcProduct> {
  const { data } = await api.post('/ecommerce/products', body)
  return data
}

export async function updateEcProduct(id: number, body: Partial<EcProduct>): Promise<EcProduct> {
  const { data } = await api.put(`/ecommerce/products/${id}`, body)
  return data
}

export async function deleteEcProduct(id: number): Promise<{ ok: boolean; note?: string }> {
  const { data } = await api.delete(`/ecommerce/products/${id}`)
  return data
}

export async function getEcProductMaterials(pid: number): Promise<{
  items: { id: number; material_id: number; kind: string }[]
}> {
  const { data } = await api.get(`/ecommerce/products/${pid}/materials`)
  return data
}

export async function linkEcProductMaterial(pid: number, material_id: number, kind: string): Promise<{ ok: boolean; id: number; note?: string }> {
  const { data } = await api.post(`/ecommerce/products/${pid}/materials`, { material_id, kind })
  return data
}

export async function unlinkEcProductMaterial(linkId: number): Promise<{ ok: boolean }> {
  const { data } = await api.delete(`/ecommerce/product-materials/${linkId}`)
  return data
}

export async function getEcOrders(params: {
  status?: string; platform?: string; customer_id?: number; search?: string;
  cross_border?: boolean; start?: string; end?: string; page?: number; page_size?: number
}): Promise<EcPage<EcOrder> & { filtered_amount_sum: number; statuses: string[] }> {
  const { data } = await api.get('/ecommerce/orders', { params })
  return data
}

export async function getEcOrder(oid: number): Promise<EcOrder> {
  const { data } = await api.get(`/ecommerce/orders/${oid}`)
  return data
}

export async function createEcOrder(body: {
  customer_id: number; items: { product_id: number; qty: number }[];
  platform?: string; payment_method?: string; discount_amount?: number;
  invoice_required?: boolean; remark?: string
}): Promise<EcOrder> {
  const { data } = await api.post('/ecommerce/orders', body)
  return data
}

export async function updateEcOrderStatus(oid: number, status: string): Promise<EcOrder> {
  const { data } = await api.put(`/ecommerce/orders/${oid}/status`, { status })
  return data
}

export async function shipEcOrder(oid: number, body: {
  courier: string; tracking_no?: string; customs_status?: string
}): Promise<EcOrder> {
  const { data } = await api.post(`/ecommerce/orders/${oid}/ship`, body)
  return data
}

export async function getEcInvoices(params: {
  status?: string; invoice_type?: string; search?: string; page?: number; page_size?: number
}): Promise<EcPage<EcInvoice> & { statuses: string[] }> {
  const { data } = await api.get('/ecommerce/invoices', { params })
  return data
}

export async function applyEcInvoice(body: {
  order_id: number; title?: string; tax_no?: string; invoice_type?: string; amount?: number
}): Promise<EcInvoice> {
  const { data } = await api.post('/ecommerce/invoices', body)
  return data
}

export async function issueEcInvoice(vid: number): Promise<EcInvoice> {
  const { data } = await api.post(`/ecommerce/invoices/${vid}/issue`)
  return data
}

export async function getEcFollowups(params: {
  status?: string; stage?: string; assignee?: string; page?: number; page_size?: number
}): Promise<EcPage<EcFollowup> & { stages: string[] }> {
  const { data } = await api.get('/ecommerce/followups', { params })
  return data
}

export async function createEcFollowup(body: {
  customer_id: number; order_id?: number; stage?: string; title?: string;
  content?: string; assignee?: string; next_action_at?: string
}): Promise<EcFollowup> {
  const { data } = await api.post('/ecommerce/followups', body)
  return data
}

export async function updateEcFollowup(fid: number, body: {
  stage?: string; title?: string; content?: string; assignee?: string;
  status?: string; next_action_at?: string
}): Promise<EcFollowup> {
  const { data } = await api.put(`/ecommerce/followups/${fid}`, body)
  return data
}

export async function getEcCustomers(params: {
  search?: string; source?: string; only_wxid_linked?: boolean; page?: number; page_size?: number
}): Promise<EcPage<EcCustomer>> {
  const { data } = await api.get('/ecommerce/customers', { params })
  return data
}

export async function getEcCustomer(cid: number): Promise<EcCustomer> {
  const { data } = await api.get(`/ecommerce/customers/${cid}`)
  return data
}

export async function getEcCustomerByWxid(wxid: string): Promise<EcCustomer & { found: boolean }> {
  const { data } = await api.get(`/ecommerce/customers/by-wxid/${encodeURIComponent(wxid)}`)
  return data
}

// ==================== 渠道连接器 ====================

export interface ConnectorInfo {
  key: string
  name: string
  kind: string
  mode: string
  configured: boolean
  config_env: string[]
  api_docs: string | null
  capabilities: string[]
  last_job: { action: string; status: string; message: string | null; started_at: string | null } | null
  job_count: number
}

export interface ConnectorJob {
  id: number
  connector_key: string
  action: string
  mode: string
  status: string
  message: string | null
  items_processed: number
  payload: Record<string, any>
  started_at: string | null
  finished_at: string | null
}

export async function getConnectors(): Promise<{ items: ConnectorInfo[]; note: string }> {
  const { data } = await api.get('/connectors')
  return data
}

export async function getConnectorJobs(params?: {
  connector_key?: string; page?: number; page_size?: number
}): Promise<EcPage<ConnectorJob>> {
  const { data } = await api.get('/connectors/jobs', { params })
  return data
}

export async function connectorSyncProducts(key: string): Promise<any> {
  const { data } = await api.post(`/connectors/${key}/sync-products`)
  return data
}

export async function connectorSyncOrders(key: string): Promise<any> {
  const { data } = await api.post(`/connectors/${key}/sync-orders`)
  return data
}

export async function connectorPublish(key: string, title: string, topic?: string): Promise<any> {
  const { data } = await api.post(`/connectors/${key}/publish`, { title, topic })
  return data
}

export async function connectorFetchChats(key: string, since_days: number): Promise<any> {
  const { data } = await api.post(`/connectors/${key}/fetch-chats`, { since_days })
  return data
}

// ==================== 语音转写 (ASR) ====================

export interface AsrStats {
  engine: string
  voice_messages_total: number
  voice_messages_pending: number
  transcripts: number
  boss_recordings: number
  pushed_to_kb: number
}

export interface AsrTranscript {
  id: number
  source_type: string
  raw_chat_id: number | null
  audio_ref: string | null
  speaker: string | null
  text: string
  duration_sec: number | null
  language: string | null
  engine: string | null
  pushed_to_kb: boolean
  kb_article_id: number | null
  created_at: string | null
}

export async function getAsrStats(): Promise<AsrStats> {
  const { data } = await api.get('/asr/stats')
  return data
}

export async function getPendingVoices(limit?: number): Promise<{
  items: {
    raw_chat_id: number; session_id: string; sender_name: string | null;
    voice_path: string | null; msg_server_id: number | null;
    timestamp: number | null; has_audio_file: boolean
  }[]
  total: number
}> {
  const { data } = await api.get('/asr/pending-voices', { params: { limit } })
  return data
}

export async function transcribeVoice(raw_chat_id: number): Promise<AsrTranscript & { existed: boolean }> {
  const { data } = await api.post('/asr/transcribe-voice', { raw_chat_id }, { timeout: 180000 })
  return data
}

export async function addBossRecording(title: string, text?: string): Promise<AsrTranscript> {
  const { data } = await api.post('/asr/boss-recording', { title, text })
  return data
}

export async function getAsrTranscripts(params: {
  source_type?: string; search?: string; page?: number; page_size?: number
}): Promise<EcPage<AsrTranscript>> {
  const { data } = await api.get('/asr/transcripts', { params })
  return data
}

export async function transcriptToKnowledge(tid: number): Promise<{ ok: boolean; article_id: number; scene: string; note: string }> {
  const { data } = await api.post(`/asr/transcripts/${tid}/to-knowledge`)
  return data
}

export async function deleteAsrTranscript(tid: number): Promise<{ ok: boolean }> {
  const { data } = await api.delete(`/asr/transcripts/${tid}`)
  return data
}

export default api
