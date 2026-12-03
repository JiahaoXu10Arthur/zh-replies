import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / 'hooks' / 'zh_ask.py'


def payload(question='等 CI 绿了再 merge 吗？', label='CI 绿了', description='等 CI 绿了'):
    return {'session_id': 's1', 'tool_name': 'AskUserQuestion', 'tool_use_id': 'toolu_1',
            'tool_input': {'questions': [{'question': question, 'header': 'CI 绿了', 'multiSelect': True, 'extra': {'k': 1},
                                          'options': [{'label': label, 'description': description, 'preview': 'x'},
                                                      {'label': '不用', 'description': '直接 merge'}]}],
                           'unknown': [1, 2]}}


def run(data, home, **env):
    merged = dict(os.environ, HOME=home)
    merged.pop('ZH_REPLIES_OFF', None)
    merged.update(env)
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True, text=True, env=merged)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout) if done.stdout.strip() else None


class AskHookTests(unittest.TestCase):
    def test_replaces_question_label_description_and_keeps_everything_else(self):
        data = payload()
        with tempfile.TemporaryDirectory() as home:
            out = run(data, home)
        self.assertEqual(set(out), {'hookSpecificOutput'})
        self.assertEqual(set(out['hookSpecificOutput']), {'hookEventName', 'updatedInput'})
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'PreToolUse')
        expected = json.loads(json.dumps(data['tool_input']))
        q = expected['questions'][0]
        q['question'] = '等 CI 通过了再 merge 吗？'
        q['options'][0]['label'] = 'CI 通过了'
        q['options'][0]['description'] = '等 CI 通过了'
        self.assertEqual(out['hookSpecificOutput']['updatedInput'], expected)

    def test_nothing_to_replace_prints_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertIsNone(run(payload('一切正常吗？', '是', '确认'), home))
            self.assertFalse((Path(home) / '.claude' / 'zh-replies').exists())

    def test_off_prints_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertIsNone(run(payload(), home, ZH_REPLIES_OFF='1'))

    def test_writes_one_log_record_per_changed_string(self):
        with tempfile.TemporaryDirectory() as home:
            run(payload(), home)
            lines = (Path(home) / '.claude' / 'zh-replies' / 'display-log.jsonl').read_text().splitlines()
        records = [json.loads(line) for line in lines]
        self.assertEqual(len(records), 3)
        self.assertEqual({r['surface'] for r in records}, {'ask'})
        self.assertEqual({(r['session_id'], r['tool_use_id']) for r in records}, {('s1', 'toolu_1')})
        self.assertEqual([r['before'] for r in records], ['等 CI 绿了再 merge 吗？', 'CI 绿了', '等 CI 绿了'])
        self.assertEqual([r['after'] for r in records], ['等 CI 通过了再 merge 吗？', 'CI 通过了', '等 CI 通过了'])
        self.assertEqual(records[1]['changes'], [{'source': 'regex', 'from': 'CI 绿了', 'to': 'CI 通过了'}])
        self.assertTrue(all('ts' in r for r in records))

    def test_bad_stdin_fails_loudly(self):
        with tempfile.TemporaryDirectory() as home:
            done = subprocess.run([sys.executable, str(HOOK)], input='not json', capture_output=True, text=True, env=dict(os.environ, HOME=home))
        self.assertNotEqual(done.returncode, 0)
        self.assertNotEqual(done.returncode, 2)
