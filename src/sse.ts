// Preserve event boundaries across arbitrary network chunks, including UTF-8 split points.
export async function readSSE(response: Response, onEvent:(name:string,data:Record<string,unknown>)=>void){
  if(!response.body)throw new Error('服务未返回响应流')
  const reader=response.body.getReader(),decoder=new TextDecoder();let buffer=''
  try {while(true){const {value,done}=await reader.read();buffer+=decoder.decode(value,{stream:!done});buffer=buffer.replace(/\r\n/g,'\n');let end
    while((end=buffer.indexOf('\n\n'))>=0){const block=buffer.slice(0,end);buffer=buffer.slice(end+2);let name='message';const data=[];for(const line of block.split('\n')){if(line.startsWith('event:'))name=line.slice(6).trim();if(line.startsWith('data:'))data.push(line.slice(5).trimStart())}if(data.length)onEvent(name,JSON.parse(data.join('\n')))}if(done)break
  }}finally{reader.releaseLock()}
}
