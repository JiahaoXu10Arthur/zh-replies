"""Claude Code PreToolUse hook（matcher AskUserQuestion）：问题和选项显示给人之前，用 zh_lint.substitute 换掉词表里的词。

只换 question、option 的 label 和 description；header 和别的字段原样带回。
有改动就输出 updatedInput（完整的 tool input），并给每个被改的字符串往 display-log 追加一条 surface 为 ask 的记录；没有改动就不输出。
"""
import datetime
import json
import sys
from pathlib import Path

import zh_off
from zh_display import LOG

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import zh_lint


def main():
    payload = json.load(sys.stdin)
    if zh_off.off(payload):
        return 0
    tool_input = payload['tool_input']
    records = []

    def sub(holder, key):
        after, changes = zh_lint.substitute(holder[key])
        if changes:
            records.append({'ts': datetime.datetime.now().isoformat(timespec='seconds'), 'surface': 'ask',
                            'session_id': payload.get('session_id'), 'tool_use_id': payload.get('tool_use_id'),
                            'before': holder[key], 'after': after,
                            'changes': [{'source': 'regex', 'from': a, 'to': b} for a, b in changes]})
            holder[key] = after

    for question in tool_input['questions']:
        sub(question, 'question')
        for option in question['options']:
            sub(option, 'label')
            sub(option, 'description')
    if not records:
        return 0
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'updatedInput': tool_input}}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
