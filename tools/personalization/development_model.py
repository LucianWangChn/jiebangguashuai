"""Explicit product-only CodeArts model routing. No inferred fallback or shared audit credentials."""
import json
import os
from pathlib import Path
from .domain import AppError

DEFAULT_MODEL = "huaweicloud-maas/GLM-5.2"
PLAN_MODEL = "maas-plan/deepseek-v4.1-flash"
PLAN_BASE = "https://api.modelarts-maas.com/plan/v2"

def product_model(root):
    path = Path(root) / ".local/codearts-product-runtime/config/maas-plan.json"
    if not path.exists():
        return DEFAULT_MODEL, None
    try:
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError()
        if os.name != "nt" and path.stat().st_mode & 0o077:
            raise ValueError()
        config = json.loads(path.read_text(encoding="utf-8"))
        if set(config) != {"api_key", "base_url", "model"} or config["base_url"] != PLAN_BASE or config["model"] != "deepseek-v4.1-flash":
            raise ValueError()
        key = config["api_key"]
        if not isinstance(key, str) or not 32 <= len(key) <= 4096 or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError()
        return PLAN_MODEL, {"provider": {"maas-plan": {"name": "Huawei MaaS Token Plan", "npm": "@ai-sdk/openai-compatible", "options": {"apiKey": key, "baseURL": PLAN_BASE}, "models": {"deepseek-v4.1-flash": {"id": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash · Plan"}}}}}
    except (OSError, ValueError, TypeError, KeyError):
        raise AppError("Plan专用配置无效；已停止开发，不回退到其他计费线路。", 409, "PLAN_CONFIG_INVALID") from None

def prepare_product_model(root, runtime):
    model, config = product_model(root)
    if config is not None:
        path = Path(runtime) / "config/codearts_cli.json"
        # Create exclusively: never overwrite a CLI-owned encrypted config or stale task workspace.
        with path.open("x", encoding="utf-8") as stream:
            os.chmod(path, 0o600)
            json.dump(config, stream, ensure_ascii=False)
    return model
