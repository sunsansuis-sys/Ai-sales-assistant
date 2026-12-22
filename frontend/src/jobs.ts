import api from './api'

export type JobRequest =
  | { kind: 'clean', window_seconds: number, batch_size: number }
  | { kind: 'annotate', limit: number }
  | { kind: 'knowledge' }

export interface Job {
  id: number
  kind: JobRequest['kind']
  state: 'queued' | 'running' | 'paused' | 'failed' | 'completed' | 'cancelled'
  requested: 'paused' | 'cancelled' | null
  options: { limit?: number, window_seconds?: number, batch_size?: number }
  processed: number
  total: number | null
  error: string | null
  metrics: Record<string, number>
  retries: number
  lexical_only: boolean
  created_at: number
  updated_at: number
}

export type JobAction = 'pause' | 'resume' | 'cancel'

export async function submitJob(options: JobRequest) {
  return (await api.post<Job>('/admin/jobs', options)).data
}

export async function listJobs() {
  return (await api.get<Job[]>('/admin/jobs')).data
}

export async function changeJob(id: number, action: JobAction) {
  return (await api.post<Job>('/admin/jobs/' + id + '/' + action)).data
}
