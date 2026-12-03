"""按机制判的中文检查：把回复和 rules/mechanisms.md 交给 haiku，返回命中的句子。

走本机 Claude Code 的登录，不读用户的 CLAUDE.md，不开 tools，不留 session。
用法：printf '%s' '文本' | python3 zh_check.py
"""
import json
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import zh_lint
import zh_vocab
MECHANISMS = ROOT / 'rules' / 'mechanisms.md'
PROMPT = '''你是中文回复的审读。下面先给一种毛病的说明（它是十种里的第 %d 种，别的九种这次不管），再给一段 agent 写给用户的中文回复。
逐句读回复，只找属于这一种毛病的句子。按机制判断，说明里的例子只是帮助认出来，没列出的写法同样要报。
引号里转述别人的原话、code、链接、技术英文名词不报；引号里 agent 自己起的名字或自己的说法要报。拿不准的不放进 hits，另外列在 unsure 里，格式一样。

只输出 JSON，不加别的字：{"hits": [{"sentence": "原句", "match": "有问题的那几个字", "fix": "该怎么写"}], "unsure": [同样格式]}
没有问题就输出 {"hits": [], "unsure": []}

=== 总说明 ===
%s
=== 第 %d 种 ===
%s
=== 回复 ===
%s'''

ASKED = '''
=== 用户发给 agent 的那条消息（只取开头 %d 字）===
%s
=== 判断时 ===
用户在这条消息里提过、问过、担心过的事，回复里回答它不算第 9 种。只报用户没提过的那一半。'''
ASKED_CHARS = 1000
HAN = re.compile(r'[^\u3000-\u9fff\uff00-\uffef]')  # strips everything but CJK characters and punctuation
TOKENS = re.compile(r'[A-Za-z][A-Za-z0-9_.\-/]*|\d+(?:\.\d+)?')


def source_kept(src, dst):
    """True when every English word and number in src is still in dst (whole tokens, case-sensitive)."""
    tokens = lambda s: {t.rstrip('.-/') for t in TOKENS.findall(s)}
    return tokens(src) <= tokens(dst)


def _call(prompt, timeout, model='haiku'):
    command = zh_lint.config().get('model_command')
    if command:
        done = subprocess.run(command, input=prompt, capture_output=True, text=True, env=dict(os.environ, ZH_MODEL=model), timeout=timeout)
    else:
        env = dict(os.environ, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_AUTOUPDATER='1')
        done = subprocess.run(
            ['claude', '-p', '--model', model, '--output-format', 'json', '--tools', '', '--no-session-persistence',
             '--setting-sources', '', '--disable-slash-commands', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}'],
            input=prompt, capture_output=True, text=True, env=env, timeout=timeout)
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[:200] or 'model command exit %d' % done.returncode)
    result = done.stdout if command else json.loads(done.stdout)['result']
    start, end = result.find('{'), result.rfind('}')
    return json.loads(result[start:end + 1])


def titles():
    """rules/mechanisms.md 里每一种的标题，编号→标题。显示给用户时用标题，记录里仍记编号。"""
    text = MECHANISMS.read_text(encoding='utf-8')
    return {int(n): t.rstrip('。') for n, t in re.findall(r'^(\d+)\. \*\*(.+?)\*\*', text, re.M)}


def _hit(h):
    n = h['mechanism']
    return {'tier': '问题', 'rule': '机制%s' % n, 'title': titles().get(n, '机制%s' % n), 'match': h['match'], 'sentence': h['sentence'], 'hint': h['fix']}


def _parts():
    """mechanisms.md 拆成总说明（标题、开头、末尾两段）和每一种的那一行。"""
    lines = MECHANISMS.read_text(encoding='utf-8').split('\n')
    items = {int(m.group(1)): l for l in lines for m in [re.match(r'^(\d+)\. \*\*', l)] if m}
    head = '\n'.join(l for l in lines if not re.match(r'^\d+\. \*\*', l)).strip()
    return head, items


def check_all(text, timeout=50, vocab=(), asked=''):
    """Return (hits, unsure): what haiku is sure about, and what it was unsure about. Unsure items are for later evaluation only.
    asked: the user message this reply answers; only mechanism 9 sees it (whether something was raised decides that one).
    每一种毛病一个 prompt，十个同时调用：比合在一个 prompt 里快 3 倍、抓得多。"""
    head, items = _parts()
    off = zh_lint.disabled_rules()
    todo = [n for n in sorted(items) if '机制%s' % n not in off]

    def one(n):
        prompt = PROMPT % (n, head, n, items[n], text)
        if n == 9 and asked.strip():
            prompt += ASKED % (ASKED_CHARS, asked[:ASKED_CHARS])  # 第 9 种要知道用户提过什么，别的九种不用
        result = _call(prompt, timeout)
        return [dict(h, mechanism=n) for h in result.get('hits', [])], [dict(h, mechanism=n) for h in result.get('unsure', [])]

    with ThreadPoolExecutor(max_workers=len(todo) or 1) as pool:
        results = list(pool.map(one, todo))
    seen = set()
    hits, unsure = [], []
    for hs, us in results:
        for h in hs:
            if not h.get('match'):
                continue  # haiku sometimes answers with an empty match; nothing to show or log
            key = (h['match'], h['sentence'])
            if key in seen or (vocab and zh_vocab.used(h['match'], vocab)):
                continue
            seen.add(key)
            hits.append(_hit(h))
        unsure += [_hit(h) for h in us if h.get('match')]
    return hits, unsure


def check(text, timeout=50, vocab=()):
    return check_all(text, timeout, vocab)[0]


REWRITE_PROMPT = '''你是中文回复的审读。下面先给十种毛病的说明，再给一段 agent 写给用户的中文回复。
只改有这十种毛病的句子，改成中文日常说法；其余一个字不动。保留所有 code、链接、引号里的原话、英文技术名词、Markdown 符号、空行和换行。不加任何解释。
拿不准的不改。改的地方不能改变意思。改出来的词不能再犯这十种毛病：技术名词和动词保留英文，不翻成中文。

只输出 JSON，不加别的字：{"text": "改后的整段原样文本", "changes": [{"from": "改前的那几个字", "to": "改后的那几个字", "mechanism": 1到10的数字}]}
没有要改的就输出 {"text": 原文, "changes": []}

=== 十种毛病 ===
%s
=== 回复 ===
%s'''


def rewrite(text, timeout=20, vocab=()):
    """Ask haiku which phrases to change, then apply its from→to pairs to the original text one by one.
    Its full rewritten text is not used, so line count and Markdown structure cannot drift.
    Returns (new text, applied changes). A change whose 'from' the user has typed themselves is skipped."""
    prompt = REWRITE_PROMPT % (MECHANISMS.read_text(encoding='utf-8'), text)
    result = _call(prompt, timeout)
    if not isinstance(result.get('text'), str) or not isinstance(result.get('changes'), list):
        raise ValueError('rewrite schema')
    new, changes = text, []
    off = zh_lint.disabled_rules()
    for change in result['changes']:
        src, dst = change.get('from', ''), change.get('to', '')
        if not src or not dst or src not in new or (vocab and zh_vocab.used(src, vocab)) or '机制%s' % change.get('mechanism') in off:
            continue
        if HAN.sub('', src) == HAN.sub('', dst):
            continue  # only English or spacing differs (NHL API → NHLAPI); haiku's job is the Chinese
        if not source_kept(src, dst):
            continue
        at = new.index(src)
        if any(a < at and at + len(src) <= b for a, b in (m.span() for m in zh_lint.QUOTED.finditer(new))):
            continue  # quoted example or code: the words are cited, not used
        before, after = new[at - 1:at], new[at + len(src):at + len(src) + 1]
        if dst[:1].isascii() and dst[:1].isalnum() and zh_vocab.CJK.match(before):
            dst = ' ' + dst
        if dst[-1:].isascii() and dst[-1:].isalnum() and zh_vocab.CJK.match(after):
            dst = dst + ' '
        new = new[:at] + dst + new[at + len(src):]
        changes.append(change)
    return new, changes


if __name__ == '__main__':
    for h in check(sys.stdin.read()):
        print(f"[{h['rule']}]「{h['match']}」→ {h['hint']}\n    {h['sentence']}")
