export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}
export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { credentials: 'same-origin', ...init })
  if (!response.ok) {
    if (response.status === 401 && url !== '/api/v1/access/session' && typeof window !== 'undefined') window.dispatchEvent(new Event('rag-session-expired'))
    const body = await response.json().catch(() => null)
    throw new ApiError(typeof body?.detail === 'string' ? body.detail : `请求失败（${response.status}）`, response.status)
  }
  if (init?.method && !['GET','HEAD'].includes(init.method.toUpperCase()) && !url.includes('/access/')) window.dispatchEvent(new Event('rag-data-changed'))
  return response.status === 204 ? undefined as T : response.json()
}
export const jsonBody = (body: unknown, method = 'POST'): RequestInit => ({method, headers: {'Content-Type':'application/json'}, body:JSON.stringify(body)})
