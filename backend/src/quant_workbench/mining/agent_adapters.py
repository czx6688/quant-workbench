"""Trusted adapters for research agents. The queue owns job state and cancellation."""
import json
import os
import time
from typing import Protocol


class AgentAdapter(Protocol):
    def submit(self, queue, row, model, write_json): ...


class JsonQueueAdapter:
    def submit(self, queue, row, model, write_json):
        root = queue.settings.rd_spool
        instance = row.spec.get("agent_id") or "rdagent"
        if instance == "rdagent":
            spool = root
        else:
            shared = queue.settings.agent_spool_root or (root.with_name(root.name + ".agents") if root else None)
            spool = shared / instance if shared else None
            if spool and root and spool.resolve().is_relative_to(root.resolve()):
                raise ValueError("独立 Agent 队列须位于内置控制器挂载范围之外")
        if not spool:
            raise ValueError("尚未配置 Agent 提案队列")
        task=spool/f"{row.id}-{row.attempt+1}"
        task.mkdir(parents=True,exist_ok=False)
        if os.name=="posix":
            task.chmod(0o2770)
        request={"goal":row.spec["goal"],"count":row.spec["count"]}
        if model:
            request.update(protocol=2,model=model.model,tools=["propose_factors"])
        write_json(task/("request-v2.json" if model else "request.json"),request)
        deadline=time.monotonic()+180
        calls=0
        try:
            while time.monotonic()<deadline:
                queue.active(row.id)
                rpc=task/f"model-{calls}.json"
                if model and rpc.is_file():
                    if calls>=2 or rpc.is_symlink() or rpc.stat().st_size>50000:
                        raise ValueError("Agent 模型请求超过限制")
                    prompt=json.loads(rpc.read_text(encoding="utf8"))["prompt"]
                    if not isinstance(prompt,str) or not 0<len(prompt)<=24000:
                        raise ValueError("Agent 模型输入无效")
                    response=model.generate(prompt)
                    queue.active(row.id,stage="Agent 模型调用完成")
                    write_json(task/f"reply-{calls}.json",{"text":response})
                    calls+=1
                result=task/"proposals.json"
                if result.is_file():
                    if result.is_symlink() or result.stat().st_size>=65536:
                        raise ValueError("Agent 提案过大")
                    if model and calls==0:
                        raise ValueError("Agent 未使用绑定模型")
                    payload=json.loads(result.read_text(encoding="utf8"))
                    if payload.get("tool", "propose_factors") != "propose_factors":
                        raise ValueError("Agent 请求了未注册的工具")
                    return payload["items"], dict(payload["trace"], agent=instance, model_calls=calls, tool="propose_factors")
                if (task/"failed").exists():
                    raise ValueError("Agent 提案失败，请查看独立日志")
                queue.stop_event.wait(.3)
            raise TimeoutError("Agent 提案超时")
        finally:
            write_json(task/"closed.json",{})


ADAPTERS: dict[str,AgentAdapter]={"rdagent":JsonQueueAdapter(),"json-queue":JsonQueueAdapter()}
