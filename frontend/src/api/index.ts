import client from './client'

export const authApi = {
  login: (email: string, password: string) => client.post('/auth/login', { email, password }),
  register: (email: string, password: string, display_name = '') =>
    client.post('/auth/register', { email, password, display_name }),
  me: () => client.get('/auth/me'),
  searchUsers: (email: string) => client.get('/auth/users', { params: { email } }),
}

export const projectApi = {
  list: (params: any) => client.get('/projects', { params }),
  create: (data: any) => client.post('/projects', data),
  get: (id: number) => client.get(`/projects/${id}`),
  episodes: (id: number) => client.get(`/projects/${id}/episodes`),
  update: (id: number, data: any) => client.patch(`/projects/${id}`, data),
  remove: (id: number) => client.delete(`/projects/${id}`),
  archive: (id: number) => client.post(`/projects/${id}/archive`),
  overview: (id: number) => client.get(`/projects/${id}/overview`),
  trash: () => client.get('/projects/trash'),
  restore: (id: number) => client.post(`/projects/trash/${id}/restore`),
  purge: (id: number) => client.delete(`/projects/trash/${id}`),
  members: (id: number) => client.get(`/projects/${id}/members`),
  addMember: (id: number, data: any) => client.post(`/projects/${id}/members`, data),
  updateMember: (id: number, memberId: number, data: any) =>
    client.patch(`/projects/${id}/members/${memberId}`, data),
  removeMember: (id: number, memberId: number) => client.delete(`/projects/${id}/members/${memberId}`),
}

export const scriptApi = {
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return client.post('/scripts/upload', form, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  list: (projectId: number) => client.get(`/projects/${projectId}/scripts`),
  get: (id: number) => client.get(`/scripts/${id}`),
  versions: (id: number) => client.get(`/scripts/${id}/versions`),
  update: (id: number, data: any) => client.patch(`/scripts/${id}`, data),
  parse: (id: number) => client.post(`/scripts/${id}/parse`),
  drafts: (projectId: number, status = 'pending') =>
    client.get('/entity-drafts', { params: { project_id: projectId, status } }),
  confirmDraft: (id: number) => client.post(`/entity-drafts/${id}/confirm`),
  confirmBatch: (projectId: number) => client.post(`/entity-drafts/confirm-batch`, null, { params: { project_id: projectId } }),
  discardDraft: (id: number) => client.post(`/entity-drafts/${id}/discard`),
  updateDraft: (id: number, data: any) => client.patch(`/entity-drafts/${id}`, data),
}

export const assetApi = {
  list: (projectId: number, params: any = {}) => client.get('/assets', { params: { project_id: projectId, ...params } }),
  create: (data: any) => client.post('/assets', data),
  get: (id: number) => client.get(`/assets/${id}`),
  update: (id: number, data: any) => client.patch(`/assets/${id}`, data),
  versions: (id: number) => client.get(`/assets/${id}/versions`),
  rollback: (id: number, versionId: number) => client.post(`/assets/${id}/rollback`, { version_id: versionId }),
  uploadReference: (id: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return client.post(`/assets/${id}/references`, form, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  generateReference: (id: number) => client.post(`/assets/${id}/generate-reference`, null, { timeout: 200000 }),
  generateReferenceBatch: (data: { project_id: number; asset_ids?: number[] }) =>
    client.post('/assets/generate-references/batch', data, { timeout: 600000 }),
  remove: (id: number) => client.delete(`/assets/${id}`),
  impact: (id: number) => client.get(`/assets/${id}/impact`),
}

export const storyboardApi = {
  generate: (data: any) => client.post('/storyboards/generate', data),
  list: (projectId: number) => client.get(`/projects/${projectId}/storyboards`),
  get: (id: number) => client.get(`/storyboards/${id}`),
  shots: (params: any) => client.get('/shots', { params }),
  updateShot: (id: number, data: any) => client.patch(`/shots/${id}`, data),
  addBinding: (id: number, data: any) => client.post(`/shots/${id}/bindings`, data),
  removeBinding: (id: number, bindingId: number) => client.delete(`/shots/${id}/bindings/${bindingId}`),
  pin: (id: number, locked = true) => client.post(`/shots/${id}/pin`, { locked }),
}

export const mediaGenerationApi = {
  video: (data: any) => client.post('/media-generation/video', data, { timeout: 900000 }),
  speech: (data: any) => client.post('/media-generation/speech', data, { timeout: 180000 }),
}

export const generationApi = {
  createJobs: (data: any) => {
    const params = { ...(data.params || {}) }
    params.idempotency_key ||= globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`
    return client.post('/generation/jobs', { ...data, params })
  },
  jobs: (params: any) => client.get('/generation/jobs', { params }),
  stats: (projectId: number) => client.get('/generation/stats', { params: { project_id: projectId } }),
  job: (id: number) => client.get(`/generation/jobs/${id}`),
  retry: (id: number) => client.post(`/generation/jobs/${id}/retry`),
  cancel: (id: number) => client.post(`/generation/jobs/${id}/cancel`),
  remove: (id: number) => client.delete(`/generation/jobs/${id}`),
  removeAll: (projectId: number) => client.delete('/generation/jobs', { params: { project_id: projectId } }),
  clips: (projectId: number, shotId?: number) =>
    client.get('/clips', { params: { project_id: projectId, ...(shotId ? { shot_id: shotId } : {}) } }),
  removeClip: (id: number) => client.delete(`/clips/${id}`),
  review: (id: number, data: any) => client.post(`/clips/${id}/review`, data),
}

export const canvasApi = {
  get: (projectId: number) => client.get('/canvas/graphs', { params: { project_id: projectId } }),
  create: (data: any) => client.post('/canvas/graphs', data),
  update: (id: number, data: any) => client.patch(`/canvas/graphs/${id}`, data),
  run: (id: number, data: any) => client.post(`/canvas/graphs/${id}/run`, data),
  saveTemplate: (id: number) => client.post(`/canvas/graphs/${id}/save-template`),
  templates: () => client.get('/canvas/templates'),
  applyTemplate: (templateId: number, projectId: number) =>
    client.post(`/canvas/templates/${templateId}/apply`, null, { params: { project_id: projectId } }),
}

export const timelineApi = {
  get: (projectId: number) => client.get(`/timelines/${projectId}`),
  media: (projectId: number) => client.get(`/timelines/${projectId}/media`),
  detail: (id: number) => client.get(`/timeline/${id}`),
  save: (id: number, data: any) => client.patch(`/timelines/${id}`, data),
  autoFill: (id: number) => client.post(`/timelines/${id}/auto-fill`),
  versions: (projectId: number) => client.get(`/timelines/${projectId}/versions`),
  removeVersion: (id: number) => client.delete(`/timelines/${id}`),
  removeMedia: (id: number, projectId: number) => client.delete(`/timeline-media/${id}`, { params: { project_id: projectId } }),
  bulkRemoveMedia: (projectId: number, data: { clip_ids: number[]; timeline_media_ids: number[]; stored_paths?: string[] }) =>
    client.post(`/projects/${projectId}/media/bulk-delete`, data),
}

export const syncApi = {
  preview: (data: any) => client.post('/sync/preview', data),
  create: (data: any) => client.post('/sync/batches', data),
  list: (projectId: number) => client.get('/sync/batches', { params: { project_id: projectId } }),
  rollback: (id: number) => client.post(`/sync/batches/${id}/rollback`),
}

export const exportApi = {
  mp4: (data: any) => client.post('/export/mp4', data),
  jianying: (data: any) => client.post('/export/jianying', data),
  get: (id: number) => client.get(`/export/${id}`),
  list: (projectId: number) => client.get('/export', { params: { project_id: projectId } }),
}

export const providerApi = {
  platforms: () => client.get('/model-providers/platforms'),
  list: (projectId?: number) => client.get('/model-providers', { params: { project_id: projectId } }),
  reorder: (providerIds: number[]) => client.put('/model-providers/order', { provider_ids: providerIds }),
  create: (data: any) => client.post('/model-providers', data),
  update: (id: number, data: any) => client.patch(`/model-providers/${id}`, data),
  remove: (id: number) => client.delete(`/model-providers/${id}`),
  test: (id: number, testPrompt = '你好，请回复 pong') =>
    client.post(`/model-providers/${id}/test`, { test_prompt: testPrompt }),
  discoverModels: (id: number) => client.post(`/model-providers/${id}/discover-models`),
  configs: (providerId: number) => client.get('/model-configs', { params: { provider_id: providerId } }),
  createConfig: (data: any) => client.post('/model-configs', data),
  updateConfig: (id: number, data: any) => client.patch(`/model-configs/${id}`, data),
  deleteConfig: (id: number) => client.delete(`/model-configs/${id}`),
  defaultProvider: () => client.get('/settings/default-provider'),
  setDefault: (providerId: number) => client.put('/settings/default-provider', { provider_id: providerId }),
  modelSelections: () => client.get('/settings/model-selections'),
  setModelSelection: (capability: string, data: any) =>
    client.put(`/settings/model-selections/${capability}`, data),
}

export const usageApi = {
  summary: (params: any) => client.get('/usage', { params }),
  logs: (params: any) => client.get('/usage/logs', { params }),
}

export const auditApi = {
  list: (params: any) => client.get('/audit-logs', { params }),
}
