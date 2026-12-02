import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from quant_workbench.infrastructure.auth import (
    AuthRepository, AuthResult, COOKIE_NAME, SESSION_SECONDS,
)

router = APIRouter(prefix='/api/v1/auth', tags=['local authentication'])
ORIGINS = {f'http://{host}:{port}' for host in ('127.0.0.1', 'localhost', '[::1]') for port in (5173, 4173, 8000)}
AUTH_PATH = '/api/v1/auth'
PASSWORD_CONTROLS = re.compile(r'[\x00-\x1f\x7f-\x9f]')
ANONYMOUS = {
    ('GET', '/api/v1/health/live'), ('GET', '/api/v1/health/ready'),
    ('GET', f'{AUTH_PATH}/status'), ('POST', f'{AUTH_PATH}/login'),
    ('POST', f'{AUTH_PATH}/logout'), ('POST', f'{AUTH_PATH}/password'),
}


class Login(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    username: str = Field(min_length=1, max_length=32, pattern=r'^[A-Za-z0-9]+$')
    password: str


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    current_password: str
    new_password: str


def rejects_origin(request: Request, *, required=False):
    origin = request.headers.get('origin')
    invalid_origin = (required or origin is not None) and origin not in ORIGINS
    return invalid_origin or request.headers.get('sec-fetch-site') == 'cross-site'


def require_local_origin(request: Request):
    if rejects_origin(request, required=True):
        raise HTTPException(403, detail={'message': '仅允许本机工作台页面提交操作'})


def api_error(status, message, headers=None):
    return JSONResponse({'detail': {'message': message}}, status_code=status, headers=headers)


async def authorize(request: Request):
    """Authenticate API requests before any protected handler can read or change data."""
    path, method = request.url.path, request.method
    if not (path == '/api' or path.startswith('/api/')):
        return None
    if rejects_origin(request):
        return api_error(403, '仅允许本机工作台页面访问')
    origin_allowed = (method, path) in ANONYMOUS
    if origin_allowed and (path.endswith('/login') or path.startswith('/api/v1/health/')):
        return None

    try:
        session = await run_in_threadpool(AuthRepository(request.app.state.engine).current, request.cookies.get(COOKIE_NAME))
    except SQLAlchemyError:
        return api_error(503, '数据库未就绪，请重启一键启动器以升级迁移')
    request.state.auth_session = session
    if origin_allowed:
        return None
    if session is None:
        return api_error(401, '请先登录量化工作台')
    return None


async def parse_secret_body(request, model):
    require_local_origin(request)
    if request.headers.get('content-type', '').split(';', 1)[0].lower() != 'application/json':
        raise HTTPException(415, detail={'message': '请以 JSON 提交请求'})
    try:
        return model.model_validate_json(await request.body())
    except ValidationError:
        # Validation inputs can contain credentials. Never return them.
        message = ('请输入当前密码和新密码' if model is PasswordChange
                   else '用户名只能包含英文字母和数字，请填写有效的登录信息')
        raise HTTPException(422, detail={'message': message}) from None


async def auth_db(action, *args):
    try:
        return await run_in_threadpool(action, *args)
    except SQLAlchemyError:
        raise HTTPException(503, detail={'message': '数据库未就绪，请重启一键启动器以升级迁移'}) from None


def status_payload(session):
    return {
        'username': session.username if session else None,
        'password_change_required': False,
        'expires_at': session.expires_at if session else None,
    }


def revoke_resources(request, session_ids):
    callback = getattr(request.app.state, 'on_auth_session_end', None)
    if callback is not None:
        for identity in session_ids:
            callback(identity)


def auth_response(request: Request, result: AuthResult):
    if result.reason == 'throttled':
        return api_error(429, '尝试次数过多，请稍后重试', {'Retry-After': str(result.retry_after)})
    if result.reason == 'invalid':
        return api_error(401, '用户名或密码错误')
    if result.reason == 'unauthorized':
        return api_error(401, '登录会话已失效，请重新登录')
    if result.reason == 'same_password':
        return api_error(422, '新密码必须与当前密码不同')

    revoke_resources(request, result.revoked)
    response = JSONResponse(status_payload(result.session))
    response.set_cookie(COOKIE_NAME, result.token, httponly=True, samesite='strict', secure=request.url.scheme == 'https',
                        max_age=SESSION_SECONDS, path='/api')
    return response


@router.get('/status')
def status(request: Request):
    response = JSONResponse(status_payload(request.state.auth_session))
    if request.state.auth_session is None and request.cookies.get(COOKIE_NAME):
        response.delete_cookie(COOKIE_NAME, path='/api', httponly=True, samesite='strict')
    return response


@router.post('/login')
async def login(request: Request):
    body = await parse_secret_body(request, Login)
    repository = AuthRepository(request.app.state.engine)
    return auth_response(request, await auth_db(repository.login, body.username, body.password, request.cookies.get(COOKIE_NAME)))


@router.post('/password')
async def change_password(request: Request):
    body = await parse_secret_body(request, PasswordChange)
    session = request.state.auth_session
    if session is None:
        raise HTTPException(401, detail={'message': '登录会话已失效，请重新登录'})
    if not body.new_password.strip():
        raise HTTPException(422, detail={'message': '请输入非空白的新密码'})
    if PASSWORD_CONTROLS.search(body.new_password):
        raise HTTPException(422, detail={'message': '新密码不能包含控制字符'})
    repository = AuthRepository(request.app.state.engine)
    return auth_response(request, await auth_db(repository.change_password, session.id, body.current_password, body.new_password))


@router.post('/logout')
async def logout(request: Request):
    require_local_origin(request)
    session = request.state.auth_session
    if session:
        revoke_resources(request, await auth_db(AuthRepository(request.app.state.engine).logout, session.id))
    response = JSONResponse(status_payload(None))
    response.delete_cookie(COOKIE_NAME, path='/api', httponly=True, samesite='strict')
    return response
