import { describe, it, expect } from 'vitest'
import { readSSE } from './sse'

describe('真实问答响应流', () => {
  it('handles Chinese UTF-8 and CRLF boundaries split byte by byte', async () => {
    const encoded = new TextEncoder().encode('event: token\r\ndata: {"text":"报销六百元"}\r\n\r\nevent: done\ndata: {"status":"completed"}\n\n')
    const body = new ReadableStream<Uint8Array>({ start(controller) { for(const byte of encoded)controller.enqueue(new Uint8Array([byte]));controller.close() } })
    const events: unknown[]=[]
    await readSSE(new Response(body),(name,data)=>events.push({name,data}))
    expect(events).toEqual([{name:'token',data:{text:'报销六百元'}},{name:'done',data:{status:'completed'}}])
  })
  it('surfaces malformed server events instead of showing false success', async () => {
    await expect(readSSE(new Response('event: token\ndata: invalid-json\n\n'),()=>{})).rejects.toThrow()
  })
})
