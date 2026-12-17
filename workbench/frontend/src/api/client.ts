export interface ApiEnvelope<T = unknown> {
  ok: boolean
  message?: string
  data?: T
  error?: {
    code?: string
    context?: unknown
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, 'signal'> {
  timeoutMs?: number
  signal?: AbortSignal
}

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly context?: unknown
  readonly payload?: unknown

  constructor(message: string, options: { status: number; code?: string; context?: unknown; payload?: unknown; cause?: unknown }) {
    super(message, options.cause === undefined ? undefined : { cause: options.cause })
    this.name = 'ApiError'
    this.status = options.status
    this.code = options.code
    this.context = options.context
    this.payload = options.payload
  }
}

function isEnvelope(value: unknown): value is ApiEnvelope {
  return typeof value === 'object' && value !== null && typeof (value as { ok?: unknown }).ok === 'boolean'
}

function fallbackMessage(response: Response, bodyText: string) {
  return bodyText.trim() || response.statusText || `HTTP ${response.status}`
}

function throwApiError(envelope: ApiEnvelope, response: Response, payload: unknown, cause?: unknown): never {
  throw new ApiError(envelope.message || `HTTP ${response.status}`, {
    status: response.status,
    code: envelope.error?.code || (response.ok ? 'API_ERROR' : 'HTTP_ERROR'),
    context: envelope.error?.context,
    payload,
    cause,
  })
}

export async function apiRequest<T = unknown>(path: string, options: ApiRequestOptions = {}): Promise<ApiEnvelope<T>> {
  const { timeoutMs = 30_000, signal, headers: inputHeaders, ...requestOptions } = options
  const controller = new AbortController()
  let timedOut = false
  const timeout = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  const onAbort = () => controller.abort()
  signal?.addEventListener('abort', onAbort, { once: true })
  if (signal?.aborted) controller.abort()

  const headers = new Headers(inputHeaders)
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')
  if (requestOptions.body !== undefined && typeof requestOptions.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  try {
    let response: Response
    try {
      response = await fetch(path, { ...requestOptions, headers, signal: controller.signal })
    } catch (cause) {
      if (timedOut) throw new ApiError('请求超时，请稍后重试。', { status: 0, code: 'TIMEOUT', cause })
      if (signal?.aborted) throw new ApiError('请求已取消。', { status: 0, code: 'ABORTED', cause })
      throw new ApiError(cause instanceof Error ? cause.message : '网络请求失败。', { status: 0, code: 'NETWORK_ERROR', cause })
    }

    let bodyText: string
    try {
      bodyText = await response.text()
    } catch (cause) {
      if (timedOut) throw new ApiError('请求超时，请稍后重试。', { status: 0, code: 'TIMEOUT', cause })
      if (signal?.aborted) throw new ApiError('请求已取消。', { status: 0, code: 'ABORTED', cause })
      throw new ApiError('读取服务端响应失败。', { status: response.status, code: 'NETWORK_ERROR', cause })
    }
    const contentType = response.headers.get('content-type') || ''
    const isJsonContent = /(?:application\/json|\+json)(?:\s*;|$)/i.test(contentType)
    if (!isJsonContent) {
      if (!response.ok) {
        throw new ApiError(fallbackMessage(response, bodyText), { status: response.status, code: 'HTTP_ERROR', context: { statusText: response.statusText }, payload: bodyText })
      }
      throw new ApiError('服务端返回了非 JSON 响应。', { status: response.status, code: 'INVALID_RESPONSE', payload: bodyText })
    }

    let payload: unknown
    try {
      payload = bodyText ? JSON.parse(bodyText) : undefined
    } catch (cause) {
      const message = fallbackMessage(response, bodyText)
      if (!response.ok) {
        throw new ApiError(message, { status: response.status, code: 'HTTP_ERROR', context: { statusText: response.statusText }, payload: bodyText, cause })
      }
      throw new ApiError('服务端返回了无法解析的 JSON。', { status: response.status, code: 'INVALID_RESPONSE', payload: bodyText, cause })
    }

    if (!isEnvelope(payload)) {
      if (!response.ok) {
        throw new ApiError(fallbackMessage(response, bodyText), { status: response.status, code: 'HTTP_ERROR', context: { statusText: response.statusText }, payload })
      }
      throw new ApiError('服务端响应不符合 API 外壳约定。', { status: response.status, code: 'INVALID_RESPONSE', payload })
    }
    if (!response.ok || !payload.ok) throwApiError(payload, response, payload)
    return payload as ApiEnvelope<T>
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', onAbort)
  }
}
