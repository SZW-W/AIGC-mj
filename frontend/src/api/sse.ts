export interface SSEHandlers {
  onMeta?: (data: any) => void
  onChunk?: (data: { text: string }) => void
  onNotice?: (data: { message: string }) => void
  onDone?: (data: any) => void
  onError?: (data: { message: string }) => void
}

export async function streamScriptGenerate(payload: any, handlers: SSEHandlers): Promise<void> {
  const token = localStorage.getItem('aigc_token')
  const resp = await fetch('/api/v1/scripts/generate', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(payload),
  })
  if (!resp.ok || !resp.body) {
    const text = await resp.text()
    let message = text
    try {
      const payload = JSON.parse(text)
      message = payload.message || payload.detail?.message || text
    } catch {
      // Keep the response body when the server returns plain text.
    }
    throw new Error(message || `HTTP ${resp.status}`)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let eventName = 'message'
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx = buffer.indexOf('\n\n')
    while (idx !== -1) {
      const block = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let dataLine = ''
      let evt = 'message'
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) evt = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLine += line.slice(5).trim()
      }
      eventName = evt
      if (dataLine) {
        try {
          const data = JSON.parse(dataLine)
          if (eventName === 'meta') handlers.onMeta?.(data)
          else if (eventName === 'chunk') handlers.onChunk?.(data)
          else if (eventName === 'notice') handlers.onNotice?.(data)
          else if (eventName === 'done') handlers.onDone?.(data)
          else if (eventName === 'error') handlers.onError?.(data)
        } catch {
          // ignore malformed chunk
        }
      }
      idx = buffer.indexOf('\n\n')
    }
  }
}
