import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / 'hooks'
REPLY = '等 CI 绿了由你 merge。'
PEER = 'Another Claude session sent a message:\n<cross-session-message from="local_x">看一下这个</cross-session-message>'
TASK = '<task-notification>\n<task-id>t</task-id>\n</task-notification>'


def user(text):
    return {'type': 'user', 'message': {'role': 'user', 'content': text}}


def assistant(text):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}


def goal(met):
    return {'type': 'attachment', 'attachment': {'type': 'goal_status', 'met': met, 'condition': 'tests pass'}}


def transcript(entries):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8')
    for entry in entries:
        tmp.write(json.dumps(entry, ensure_ascii=False) + '\n')
    tmp.close()
    return tmp.name


class Sandbox:
    """A HOME and a stand-in `claude` on PATH that records each call and answers with nothing to change."""

    def __init__(self):
        self.home = Path(tempfile.mkdtemp())
        self.bin = Path(tempfile.mkdtemp())
        answer = json.dumps({'result': json.dumps({'hits': [], 'unsure': [], 'text': REPLY + '\n', 'changes': []}, ensure_ascii=False)}, ensure_ascii=False)
        script = self.bin / 'claude'
        script.write_text('#!/bin/sh\ncat >/dev/null\ntouch "$0.call.$$"\nprintf %s \'' + answer + '\'\n')
        script.chmod(0o755)

    def run(self, hook, payload):
        env = {k: v for k, v in os.environ.items() if k not in ('ZH_LINT_NO_MODEL', 'ZH_DISPLAY_NO_MODEL', 'ZH_REPLIES_OFF', 'CLAUDE_PLUGIN_ROOT')}
        env.update(HOME=str(self.home), PATH=str(self.bin) + ':' + os.environ['PATH'])
        done = subprocess.run([sys.executable, str(HOOKS / hook)], input=json.dumps(payload), capture_output=True, text=True, env=env)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def model_calls(self):
        return len(list(self.bin.glob('claude.call.*')))

    def log(self, name):
        path = self.home / '.claude' / 'zh-replies' / name
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def three_hooks(entries, prompt):
    """Run the three hooks on one turn. Returns (checklist attached, model calls by display, model calls by stop, stop-log record, display-log record)."""
    box = Sandbox()
    path = transcript(entries)
    attached = bool(box.run('zh_prompt_submit.py', {'session_id': 's', 'prompt': prompt, 'transcript_path': path, 'hook_event_name': 'UserPromptSubmit'}).strip())
    box.run('zh_display.py', {'session_id': 's', 'transcript_path': path, 'turn_id': 't', 'message_id': 'm', 'index': 0, 'final': True, 'delta': REPLY + '\n'})
    display_calls = box.model_calls()
    box.run('zh_lint_stop.py', {'session_id': 's', 'transcript_path': path, 'hook_event_name': 'Stop', 'stop_hook_active': False})
    return attached, display_calls, box.model_calls() - display_calls, box.log('stop-log.jsonl')[-1], box.log('display-log.jsonl')[-1]


class TurnTests(unittest.TestCase):
    def assert_regex_only(self, entries, prompt, attached):
        got_attached, display_calls, stop_calls, stop, display = three_hooks(entries, prompt)
        self.assertEqual(got_attached, attached)
        self.assertEqual((display_calls, stop_calls), (0, 0))
        self.assertFalse(stop['human'])
        self.assertEqual([h['match'] for h in stop['hits']], ['CI 绿了'])
        self.assertEqual(display['after'], '等 CI 通过了由你 merge。\n')
        self.assertIn({'source': 'haiku', 'skipped': 'unattended turn'}, display['changes'])

    def assert_full(self, entries):
        attached, display_calls, stop_calls, stop, display = three_hooks(entries, '问个问题')
        self.assertTrue(attached)
        self.assertEqual(display_calls, 1)
        self.assertGreater(stop_calls, 0)
        self.assertTrue(stop['human'])
        self.assertNotIn({'source': 'haiku', 'skipped': 'unattended turn'}, display['changes'])

    def test_turn_started_by_a_person_gets_the_checklist_and_the_model(self):
        self.assert_full([user('问个问题'), assistant(REPLY)])

    def test_turn_started_by_another_session_runs_regex_only(self):
        self.assert_regex_only([user(PEER), assistant(REPLY)], PEER, attached=False)

    def test_turn_while_a_goal_is_active_runs_regex_only(self):
        self.assert_regex_only([goal(False), user('问个问题'), assistant(REPLY)], '问个问题', attached=False)

    def test_turn_after_the_goal_ended_gets_the_checklist_and_the_model(self):
        self.assert_full([goal(False), user('先做这个'), assistant('好。'), goal(True), user('问个问题'), assistant(REPLY)])

    def test_turn_started_by_a_task_notification_runs_regex_only(self):
        self.assert_regex_only([user(TASK), assistant(REPLY)], TASK, attached=False)

    def display_calls(self, started_prompt_id):
        box = Sandbox()
        path = transcript([dict(user(PEER), promptId=started_prompt_id)])
        box.run('zh_display.py', {'session_id': 's', 'transcript_path': path, 'prompt_id': 'this-turn', 'turn_id': 't', 'message_id': 'm', 'index': 0, 'final': True, 'delta': REPLY + '\n'})
        return box.model_calls()

    def test_display_calls_the_model_when_the_transcript_has_not_caught_up_with_this_turn(self):
        self.assertEqual(self.display_calls('this-turn'), 0)
        self.assertEqual(self.display_calls('previous-turn'), 1)


if __name__ == '__main__':
    unittest.main()
