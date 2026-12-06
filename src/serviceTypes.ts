import { request } from './api'

export type Principal = { id: string; name?: string; role: 'admin' | 'manager' | 'user'; kbIds: string[] }
export type ModelOption = { capability: string; configured: boolean; model: string | null; enabled: boolean | null }
export type Knowledge = { documents: number; indexedDocuments: number; chunks: number; id: string; name: string; description: string; department: string; color: string; published: boolean; embedding: string; chunkSize: number; overlap: number; strategy: string; updated: string }
export type Assistant = { id: string; name: string; description: string; kbIds: string[]; model: string; prompt: string; topK: number; threshold: number; rerank: boolean; version: number; publishedVersion: number | null; published: boolean; hasUnpublishedChanges: boolean; canChat: boolean; canManage: boolean; unavailableReasons: string[]; updated: string }
export async function getAll<T>(url: string): Promise<T[]> {
  const all: T[] = []; let offset = 0
  while (true) {
    const result = await request<{ items: T[]; total: number }>(`${url}${url.includes('?') ? '&' : '?'}limit=200&offset=${offset}`)
    all.push(...result.items); offset += result.items.length
    if (offset >= result.total || !result.items.length) return all
  }
}
