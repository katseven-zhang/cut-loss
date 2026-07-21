#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
llm_client.py — OpenAI 兼容 LLM 客户端封装（stdlib only，无第三方依赖）

设计目标：
1. 用户在 config.yaml 填 base_url + api_key + model 三个字段就能用
2. 不引入 openai/httpx/requests 等第三方包，最大限度降低依赖
3. 配置缺失时优雅降级（返回 None 或抛明确错误）
4. 支持代理、超时、温度等常用参数
"""
import json
import os
import urllib.request
import urllib.error
import urllib.parse
from typing import Optional


class LLMConfigError(Exception):
    """LLM 配置缺失或无效"""
    pass


class LLMClient:
    """
    OpenAI 兼容接口的轻量封装。

    用法：
        from llm_client import LLMClient
        client = LLMClient(config_dict)
        if client.is_configured():
            resp = client.chat("请分析...", system="你是 A 股分析师")
        else:
            # 降级到纯模板渲染
            pass
    """

    def __init__(self, llm_cfg: dict):
        """
        llm_cfg 期望字段（与 config.yaml 一致）：
            base_url: str   - API 根地址，如 https://api.deepseek.com/v1
            api_key: str    - API key
            model: str      - 模型名，如 deepseek-chat
            temperature: float (optional, default 0.3)
            max_tokens: int (optional, default 4000)
            timeout: int (optional, default 60)
            proxy: str (optional, like http://127.0.0.1:7890)
        """
        self.base_url = (llm_cfg.get("base_url") or "").rstrip("/")
        self.api_key = llm_cfg.get("api_key") or ""
        self.model = llm_cfg.get("model") or ""
        self.temperature = float(llm_cfg.get("temperature", 0.3))
        self.max_tokens = int(llm_cfg.get("max_tokens", 4000))
        self.timeout = int(llm_cfg.get("timeout", 60))
        self.proxy = (llm_cfg.get("proxy") or "").strip()
        # 内部 handlers（用于代理）
        self._opener = None
        if self.proxy:
            self._opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
            )

    def is_configured(self) -> bool:
        """检查三要素是否齐全"""
        return bool(self.base_url and self.api_key and self.model)

    def chat(
        self,
        prompt: str,
        system: str = "",
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> str:
        """
        发送 chat 请求，返回 assistant 文本。

        prompt:   用户问题
        system:   系统提示（可选）
        temperature: 覆盖默认温度
        json_mode: 是否强制 JSON 输出（兼容 OpenAI response_format）
        """
        if not self.is_configured():
            raise LLMConfigError(
                "LLM 未配置：请在 config.yaml 填写 llm.base_url / api_key / model"
            )

        url = f"{self.base_url}/chat/completions"
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature if temperature is not None else self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "stock-research-skill/1.0",
        }

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")

        try:
            if self._opener:
                resp = self._opener.open(req, timeout=self.timeout)
            else:
                resp = urllib.request.urlopen(req, timeout=self.timeout)
            body = resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", "ignore")[:500]
            except Exception:
                pass
            raise RuntimeError(f"LLM HTTP {e.code} {e.reason}: {err_body}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"LLM 网络错误: {e.reason}") from e

        try:
            obj = json.loads(body)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"LLM 响应非 JSON: {body[:500]}") from e

        # 兼容标准 OpenAI 格式
        try:
            return obj["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"LLM 响应缺少 choices: {obj}") from e

    def chat_json(self, prompt: str, system: str = "") -> dict:
        """chat 的便捷方法，自动 json.loads"""
        text = self.chat(prompt, system=system, json_mode=True)
        # 去掉可能的 ```json 包装
        text = text.strip()
        if text.startswith("```"):
            # 处理 ```json ... ``` 或 ``` ... ```
            lines = text.split("\n")
            text = "\n".join(lines[1:-1]) if lines[-1].strip().startswith("```") else "\n".join(lines[1:])
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"LLM 返回非 JSON: {text[:500]}") from e


def load_llm_from_config(config_path: str) -> LLMClient:
    """
    从 config.yaml 加载 LLM 配置（极简 YAML 解析，只支持 key: value 结构）。
    为避免引入 pyyaml 依赖，手工解析所需字段。
    """
    cfg = {"base_url": "", "api_key": "", "model": "",
           "temperature": 0.3, "max_tokens": 4000, "timeout": 60, "proxy": ""}
    if not os.path.exists(config_path):
        return LLMClient(cfg)
    with open(config_path, "r", encoding="utf-8") as f:
        in_llm = False
        for raw in f:
            line = raw.rstrip("\n")
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            # 顶层 key（无缩进）出现时，若已进入过 llm 块则离开
            is_top_level = raw[:1] not in (" ", "\t")
            if is_top_level:
                if s.startswith("llm:"):
                    in_llm = True
                    continue
                if in_llm:
                    in_llm = False
            if in_llm:
                # 取 key: value 或 key: "value"（支持行内注释）
                if ":" not in s:
                    continue
                k, _, v = s.partition(":")
                k = k.strip()
                v = v.strip()
                # 去掉行内注释：先按引号剥离值，再处理无引号情况
                if v.startswith('"') and '"' in v[1:]:
                    v = v[1:v.index('"', 1)]
                elif v.startswith("'") and "'" in v[1:]:
                    v = v[1:v.index("'", 1)]
                elif "#" in v:
                    v = v.split("#", 1)[0].strip()
                if k in cfg:
                    if k in ("temperature", "max_tokens", "timeout"):
                        try:
                            cfg[k] = float(v) if k == "temperature" else int(v)
                        except ValueError:
                            pass
                    elif v.lower() in ("true", "false"):
                        cfg[k] = (v.lower() == "true")
                    else:
                        cfg[k] = v
    return LLMClient(cfg)


if __name__ == "__main__":
    # 简单自测：检查配置
    import sys
    default_config = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.yaml")
    config_path = sys.argv[1] if len(sys.argv) > 1 else default_config
    client = load_llm_from_config(config_path)
    print(f"LLM 配置状态: {'已配置' if client.is_configured() else '未配置'}")
    if client.is_configured():
        print(f"  base_url: {client.base_url}")
        print(f"  model: {client.model}")
        try:
            test = client.chat("用一句话介绍你自己", system="你是助手")
            print(f"  测试响应: {test[:200]}")
        except Exception as e:
            print(f"  测试失败: {e}")
    else:
        print("  请在 config.yaml 的 llm 块填写 base_url / api_key / model")
