import json
import os
from pathlib import Path
import tempfile

from .models import Command


def read_document(path):
    with Path(path).open("r", encoding="utf-8-sig") as stream:
        value = json.load(stream)
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValueError("不支持的指令文件格式，要求 version 为 1")
    if not isinstance(value.get("commands"), list):
        raise ValueError("文件缺少 commands 指令列表")
    settings = value.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError("settings 必须是 JSON 对象")
    commands = [Command.from_dict(item) for item in value["commands"]]
    return commands, settings


def write_document(path, commands, settings):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"version": 1, "commands": [item.to_dict() for item in commands], "settings": settings}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
