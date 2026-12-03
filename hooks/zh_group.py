"""A/B 实验的分组：config.json 里 prompt_experiment 为 true 时，按 session_id 的 sha256 末位分成 full 和 titles 两组。"""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import zh_lint


def group(session_id):
    if zh_lint.config().get('prompt_experiment') is not True or not session_id:
        return None
    last = hashlib.sha256(session_id.encode('utf-8')).hexdigest()[-1]
    return 'full' if int(last, 16) % 2 == 0 else 'titles'
