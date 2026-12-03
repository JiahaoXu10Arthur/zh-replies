"""按 session 关掉四个 hook：设环境变量 ZH_REPLIES_OFF=1，或者在 ~/.claude/zh-replies/off/ 下放一个以 session_id 命名的空文件。"""
import os
from pathlib import Path

OFF_DIR = Path.home() / '.claude' / 'zh-replies' / 'off'


def off(payload):
    if os.environ.get('ZH_REPLIES_OFF'):
        return True
    session_id = payload.get('session_id')
    return bool(session_id) and (OFF_DIR / session_id).exists()
