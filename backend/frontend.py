"""Serve the built frontend and API from one local process, with SPA routing."""
from pathlib import Path
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

class FrontendFiles(StaticFiles):
    async def get_response(self,path,scope):
        try:
            response=await super().get_response(path,scope)
        except HTTPException as error:
            section=path.strip('/').split('/')[0]
            if error.status_code!=404 or section not in ('','workbench','models','knowledge','applications','chat','logs') or Path(path).suffix:
                raise
            response=await super().get_response('index.html',scope)
        response.headers['Cache-Control']='public, max-age=31536000, immutable' if path.startswith('assets/') else 'no-store'
        return response

def install_frontend(app,directory):
    directory=Path(directory).resolve()
    if not (directory/'index.html').is_file():
        raise RuntimeError('前端构建产物不存在，请先运行 npm run build')
    app.mount('/',FrontendFiles(directory=str(directory),html=True),name='frontend')
    app.state.frontend_served=True
