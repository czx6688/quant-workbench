"""User-owned protocol profiles and explicit per-task routes."""
import ctypes
import hmac
import secrets
import math
import os
import re
from urllib.parse import urlsplit
from uuid import uuid4
from typing import Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from .ai_provider import AIProvider, ModelProvider, ProviderError, run_transport

_APPROVAL_SCOPE=secrets.token_bytes(32)
meta = sa.MetaData()
profiles = sa.Table("ai_profiles", meta, sa.Column("id", sa.String, primary_key=True),
                    sa.Column("config", sa.JSON, nullable=False), sa.Column("secret", sa.LargeBinary),
                    sa.Column("revision", sa.String, nullable=False))
routes = sa.Table("ai_routes", meta, sa.Column("task", sa.String, primary_key=True),
                  sa.Column("provider", sa.ForeignKey("ai_profiles.id", ondelete="CASCADE"), nullable=False),
                  sa.Column("model", sa.String, nullable=False))
agents = sa.Table("ai_agents",meta,sa.Column("id",sa.String,primary_key=True),
                  sa.Column("name",sa.String,nullable=False),sa.Column("framework",sa.String,nullable=False))


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    name: str = Field(min_length=1,max_length=80)
    protocol: Literal["openai","anthropic","gemini","ollama","custom"]
    base: str = Field(min_length=1,max_length=280)
    models: list[str] = Field(default_factory=list, max_length=50)
    api_key: SecretStr | None = Field(default=None, max_length=8192)
    key_env: str = Field(default="",pattern=r"^(QW_PROVIDER_KEY_[A-Z0-9_]{1,64})?$")
    params: dict[str,float|int] = Field(default_factory=dict)
    timeout: int = Field(default=15,ge=1,le=60)
    retries: int = Field(default=0,ge=0,le=2)

    @model_validator(mode="after")
    def check(self):
        try:
            url = urlsplit(self.base)
            port = url.port
        except ValueError:
            raise ValueError("服务地址格式错误") from None
        local=url.hostname in ("localhost","127.0.0.1","::1")
        if (not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment
                or any(ord(c)<=32 or c=="\\" for c in self.base)
                or not (url.scheme=="https" or url.scheme=="http" and local and port)):
            raise ValueError("需要 HTTPS 地址或指定端口的本机 HTTP 地址")
        if any(not re.fullmatch(r"[\w.:/-]{1,160}",m) or ".." in m for m in self.models):
            raise ValueError("模型 ID 格式错误")
        if len(set(self.models))!=len(self.models):
            raise ValueError("模型 ID 重复")
        bounds={"temperature":(0,2),"top_p":(0,1),"max_tokens":(1,8192)}
        if any(k not in bounds or not math.isfinite(v) or not bounds[k][0]<=v<=bounds[k][1] for k,v in self.params.items()):
            raise ValueError("参数仅支持 temperature、top_p、max_tokens 及其有效范围")
        if "max_tokens" in self.params and int(self.params["max_tokens"])!=self.params["max_tokens"]:
            raise ValueError("max_tokens 需要整数")
        if self.api_key and self.key_env:
            raise ValueError("请仅选择一种密钥来源")
        return self


def protect(data, decrypt=False):
    if not data:
        return b""
    if os.name!="nt":
        raise ProviderError("此系统请使用 QW_PROVIDER_KEY_ 前缀的环境密钥")
    class Blob(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("ptr",ctypes.c_void_p)]
    buffer=ctypes.create_string_buffer(data)
    src=Blob(len(data),ctypes.cast(buffer,ctypes.c_void_p))
    dst=Blob()
    fn=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise ProviderError("当前操作系统账户无法读写受保护密钥")
    try:
        return ctypes.string_at(dst.ptr,dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))


def store_profile(c, body, identity=None):
    config=body.model_dump(exclude={"api_key"})
    key=body.api_key.get_secret_value() if body.api_key is not None else None
    old=None
    if identity:
        old=c.execute(sa.select(profiles).where(profiles.c.id==identity)).mappings().one_or_none()
        if not old:
            raise KeyError(identity)
        in_use=c.scalars(sa.select(routes.c.model).where(routes.c.provider==identity))
        if any(m not in body.models for m in in_use):
            raise ValueError("请先解除被移除模型的任务绑定")
        if (old.config["base"]!=body.base or old.config["protocol"]!=body.protocol) and old.secret and key is None and not body.key_env:
            raise ValueError("更换端点时需要重新输入密钥或显式清除")
    secret=protect(key.encode()) if key is not None else old.secret if old and not body.key_env else None
    actual=key or (protect(secret,True).decode() if secret else os.environ.get(body.key_env,""))
    if actual and any(actual in s for s in [body.name,body.base,*body.models]):
        raise ValueError("公开配置中包含密钥")
    values=dict(config=config,secret=secret,revision=uuid4().hex)
    if old:
        c.execute(profiles.update().where(profiles.c.id==identity).values(**values))
    else:
        identity=str(uuid4())
        c.execute(profiles.insert().values(id=identity,**values))
    return identity


class ConfiguredProvider:
    def __init__(self,row,model):
        self.check_active = None
        self.profile=row.config
        self.endpoint=self.profile["base"].rstrip("/")
        self.model=model
        self.key=protect(row.secret,True).decode() if row.secret else os.environ.get(self.profile["key_env"],"")
        if self.profile["key_env"] and not self.key:
            raise ProviderError("指定的密钥环境变量尚未设置")
        self.revision=hmac.digest(_APPROVAL_SCOPE,(row.revision+":"+model+":"+self.key).encode(),"sha256").hex()
        self.identity=row.id

    def call(self,action,message=""):
        from .provider_protocols import build, extract
        endpoint,headers,body=build(self.profile,self.model,self.key,action,message)
        params=dict(headers=headers,method="GET" if action=="models" else "POST",body=body)
        result=run_transport(endpoint,"",params,timeout=self.profile["timeout"],retries=self.profile["retries"],
                             check_active=self.check_active)
        try:
            value=extract(self.profile["protocol"],action,result)
        except (TypeError,KeyError,IndexError,AttributeError,ValueError):
            raise ProviderError("服务返回的数据与协议不匹配") from None
        if self.key and self.key in str(value):
            raise ProviderError("响应包含凭据，已丢弃")
        return value

    def generate(self,message):
        return self.call("generate",message)


def route_for(c,task):
    row=c.execute(sa.select(routes.c.provider,routes.c.model,profiles.c.revision).join(
        profiles,profiles.c.id==routes.c.provider).where(routes.c.task==task)).mappings().first()
    return dict(row) if row else None


def resolve(engine, settings, task, binding=None, *, frozen=False) -> AIProvider:
    with engine.connect() as c:
        selected=binding if frozen else route_for(c,task)
        if selected:
            row=c.execute(sa.select(profiles).where(profiles.c.id==selected["provider"])).mappings().first()
            if not row or row.revision!=selected["revision"] or selected["model"] not in row.config["models"]:
                raise ProviderError("绑定的服务配置已变化，请重新提交任务")
            return ConfiguredProvider(row,selected["model"])
    if task in ("assistant","mining"):
        return ModelProvider(settings)
    raise ProviderError("Agent 尚未绑定独立模型")
