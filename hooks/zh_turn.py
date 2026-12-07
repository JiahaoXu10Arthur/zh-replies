"""这一轮有没有人在看：开始这一轮的消息是不是人打的，`/goal` 是否生效。三个 hook 在没有人看的轮次里只运行 regex。"""
import json
from pathlib import Path

AUTOMATED = ('<task-notification>', '<system-reminder>', '<ci-monitor-event>', '<channel ', 'Stop hook feedback:', '[Request interrupted',
             'Another Claude session sent a message:')


def started_by_person(message):
    return not message.lstrip().startswith(AUTOMATED)


def turn(transcript_path):
    """Return (reply text of the current turn, the message that started it, whether a /goal is active)."""
    parts = []
    asked = ''
    goal = False
    for line in Path(transcript_path).open(encoding='utf-8'):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        attachment = entry.get('attachment')
        if isinstance(attachment, dict) and attachment.get('type') == 'goal_status':
            goal = not attachment.get('met')
            continue
        content = entry.get('message', {}).get('content')
        if entry.get('type') == 'user' and isinstance(content, str):
            parts = []
            asked = content
        elif entry.get('type') == 'assistant' and isinstance(content, list):
            texts = [p['text'] for p in content if isinstance(p, dict) and p.get('type') == 'text' and p.get('text')]
            if texts:
                parts = texts
    return '\n'.join(parts), asked, goal


def attended(asked, goal):
    return started_by_person(asked) and not goal
