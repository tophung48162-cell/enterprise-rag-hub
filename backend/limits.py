"""Bound incoming request streams before multipart spooling can exhaust disk."""
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

class BodyLimit:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        path=scope.get('path','')
        maximum=(100*1024*1024+1024*1024) if path.endswith('/documents') else 1024*1024
        headers=dict(scope.get('headers',[]))
        try:length=int(headers.get(b'content-length',b'0'))
        except ValueError:length=maximum+1
        if length>maximum:
            return await JSONResponse({'detail':'请求体超限，上传每批总计最多 100 MB'},status_code=413)(scope,receive,send)
        total=0
        async def limited_receive():
            nonlocal total
            message=await receive()
            if message['type']=='http.request':
                total+=len(message.get('body',b''))
                if total>maximum:raise HTTPException(413,'请求体超限，上传每批总计最多 100 MB')
            return message
        return await self.app(scope,limited_receive,send)
