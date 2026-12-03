import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'hooks'))
import zh_check
import zh_group
import zh_lint

STOP = ROOT / 'hooks' / 'zh_lint_stop.py'
SUBMIT = ROOT / 'hooks' / 'zh_prompt_submit.py'


def session_in(group):
    for i in range(100):
        sid = 'session-%d' % i
        if int(hashlib.sha256(sid.encode('utf-8')).hexdigest()[-1], 16) % 2 == (0 if group == 'full' else 1):
            return sid


def make_home(experiment):
    home = Path(tempfile.mkdtemp())
    if experiment:
        (home / '.claude' / 'zh-replies').mkdir(parents=True)
        (home / '.claude' / 'zh-replies' / 'config.json').write_text(json.dumps({'prompt_experiment': True}), encoding='utf-8')
    return home


def transcript(reply):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8')
    tmp.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': '问个问题'}}, ensure_ascii=False) + '\n')
    tmp.write(json.dumps({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': reply}]}}, ensure_ascii=False) + '\n')
    tmp.close()
    return tmp.name


def run_stop(home, reply, session_id='s', env=None):
    payload = {'session_id': session_id, 'transcript_path': transcript(reply), 'hook_event_name': 'Stop', 'stop_hook_active': False}
    merged = {k: v for k, v in os.environ.items() if k not in ('ZH_LINT_NO_MODEL', 'ZH_REPLIES_OFF')}
    merged.update({'HOME': str(home), 'ZH_LINT_NO_MODEL': '1'})
    merged.update(env or {})
    subprocess.run([sys.executable, str(STOP)], input=json.dumps(payload), capture_output=True, text=True, env=merged, check=True)
    log = home / '.claude' / 'zh-replies' / 'stop-log.jsonl'
    return [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []


def run_submit(home, session_id):
    payload = {'session_id': session_id, 'prompt': '你好', 'hook_event_name': 'UserPromptSubmit'}
    merged = {k: v for k, v in os.environ.items() if k not in ('CLAUDE_PLUGIN_ROOT', 'ZH_REPLIES_OFF')}
    merged['HOME'] = str(home)
    done = subprocess.run([sys.executable, str(SUBMIT)], input=json.dumps(payload), capture_output=True, text=True, env=merged, check=True)
    return json.loads(done.stdout)['hookSpecificOutput']['additionalContext']


def fake_claude(directory, script):
    path = Path(directory) / 'claude'
    path.write_text(script)
    path.chmod(0o755)
    return {'PATH': str(directory) + ':' + os.environ['PATH'], 'ZH_LINT_NO_MODEL': ''}


OPENING = '回复用中文时，写完逐句对照下面十种毛病，有就当场改掉再发。\n'
HIT = '等 CI 绿了由你 merge。'


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.saved = zh_lint.CONFIG
        self.dir = tempfile.mkdtemp()
        zh_lint.CONFIG = Path(self.dir) / 'config.json'

    def tearDown(self):
        zh_lint.CONFIG = self.saved

    def enable(self):
        zh_lint.CONFIG.write_text(json.dumps({'prompt_experiment': True}), encoding='utf-8')

    def test_same_session_same_group_and_both_groups_reachable(self):
        self.enable()
        self.assertEqual(zh_group.group(session_in('full')), 'full')
        self.assertEqual(zh_group.group(session_in('full')), 'full')
        self.assertEqual(zh_group.group(session_in('titles')), 'titles')
        self.assertEqual(zh_group.group(session_in('titles')), 'titles')

    def test_none_when_off_or_no_session(self):
        self.assertIsNone(zh_group.group(session_in('titles')))
        zh_lint.CONFIG.write_text(json.dumps({'prompt_experiment': 'yes'}), encoding='utf-8')
        self.assertIsNone(zh_group.group(session_in('titles')))
        self.enable()
        self.assertIsNone(zh_group.group(''))
        self.assertIsNone(zh_group.group(None))


class PromptSubmitTests(unittest.TestCase):
    def old_output(self, findings=''):
        mechanisms = (ROOT / 'rules' / 'mechanisms.md').read_text(encoding='utf-8')
        return OPENING + mechanisms + findings

    def test_off_or_no_session_is_the_old_output(self):
        self.assertEqual(run_submit(make_home(False), session_in('titles')), self.old_output())
        self.assertEqual(run_submit(make_home(True), ''), self.old_output())

    def test_full_group_is_the_old_output(self):
        self.assertEqual(run_submit(make_home(True), session_in('full')), self.old_output())

    def test_titles_group_shape(self):
        lines = ''.join('%d. %s\n' % (n, t) for n, t in sorted(zh_check.titles().items()))
        context = run_submit(make_home(True), session_in('titles'))
        self.assertEqual(context, OPENING + lines)
        self.assertEqual(len(context.splitlines()), 11)
        self.assertTrue(context.splitlines()[1].startswith('1. '))

    def test_titles_group_keeps_findings_section(self):
        home = make_home(True)
        sid = session_in('titles')
        run_stop(home, HIT, session_id=sid)
        context = run_submit(home, sid)
        self.assertIn('\n\n你上一条回复里查到的毛病，这次不要再犯：\n- 「CI 绿了」→ ', context)
        self.assertNotIn('**', context)


class StopHookTests(unittest.TestCase):
    def test_off_no_hits_writes_nothing(self):
        self.assertEqual(run_stop(make_home(False), '好，先看。'), [])

    def test_off_hits_keep_the_old_fields(self):
        records = run_stop(make_home(False), HIT)
        self.assertEqual(len(records), 1)
        self.assertEqual(set(records[0]), {'ts', 'session_id', 'human', 'reply', 'hits', 'unsure'})

    def test_on_without_session_id_keeps_old_behaviour(self):
        self.assertEqual(run_stop(make_home(True), '好，先看。', session_id=''), [])

    def test_on_no_hits_still_writes_record(self):
        sid = session_in('titles')
        records = run_stop(make_home(True), '好，先看。', session_id=sid)
        self.assertEqual(len(records), 1)
        self.assertEqual((records[0]['group'], records[0]['han'], records[0]['checked']), ('titles', 3, False))
        self.assertEqual(records[0]['hits'], [])

    def test_on_reply_without_han_writes_nothing(self):
        self.assertEqual(run_stop(make_home(True), 'All good.', session_id=session_in('full')), [])

    def test_han_excludes_code_but_counts_quotes(self):
        reply = "代码如下：\n```python\nprint('中文')\n```\n用 `变量名称` 后，他说「你好世界」并写道“再见”。"
        records = run_stop(make_home(True), reply, session_id=session_in('full'))
        self.assertEqual(records[0]['han'], 17)
        self.assertEqual(records[0]['group'], 'full')

    def test_check_all_error_means_checked_false(self):
        with tempfile.TemporaryDirectory() as directory:
            env = fake_claude(directory, '#!/bin/sh\ncat >/dev/null\nexit 1\n')
            records = run_stop(make_home(True), '好，先看。', session_id=session_in('full'), env=env)
        self.assertEqual(records[0]['checked'], False)

    def test_check_all_success_means_checked_true(self):
        with tempfile.TemporaryDirectory() as directory:
            env = fake_claude(directory, '#!/bin/sh\ncat >/dev/null\nprintf %s \'{"result": "{\\"hits\\": [], \\"unsure\\": []}"}\'\n')
            records = run_stop(make_home(True), '好，先看。', session_id=session_in('full'), env=env)
        self.assertEqual(records[0]['checked'], True)


if __name__ == '__main__':
    unittest.main()
