import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import zh_check
import zh_lint

FAKE = '''import json, os, sys, uuid
out = sys.argv[1]
name = uuid.uuid4().hex
open(os.path.join(out, name + '.stdin'), 'w', encoding='utf-8').write(sys.stdin.read())
open(os.path.join(out, name + '.model'), 'w', encoding='utf-8').write(os.environ['ZH_MODEL'])
if len(sys.argv) > 2:
    sys.stderr.write('boom')
    sys.exit(1)
print(json.dumps({"hits": [], "unsure": [], "text": "x", "changes": []}))
'''


class ModelCommandTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.script = self.dir / 'fake.py'
        self.script.write_text(FAKE, encoding='utf-8')
        self.out = self.dir / 'out'
        self.out.mkdir()
        self.saved, zh_lint.CONFIG = zh_lint.CONFIG, self.dir / 'config.json'
        self.addCleanup(setattr, zh_lint, 'CONFIG', self.saved)

    def use(self, *extra):
        zh_lint.CONFIG.write_text(json.dumps({'model_command': [sys.executable, str(self.script), str(self.out), *extra]}), encoding='utf-8')

    def received(self):
        return [p.read_text(encoding='utf-8') for p in sorted(self.out.glob('*.stdin'))], [p.read_text(encoding='utf-8') for p in sorted(self.out.glob('*.model'))]

    def test_config_is_empty_without_a_file_and_whole_with_one(self):
        self.assertEqual(zh_lint.config(), {})
        zh_lint.CONFIG.write_text('{"disabled_rules": ["a"], "model_command": ["x"]}', encoding='utf-8')
        self.assertEqual(zh_lint.config(), {'disabled_rules': ['a'], 'model_command': ['x']})
        self.assertEqual(zh_lint.disabled_rules(), {'a'})

    def test_check_all_runs_the_configured_command(self):
        self.use()
        hits, unsure = zh_check.check_all('这是待检查的回复。')
        self.assertEqual((hits, unsure), ([], []))
        stdins, models = self.received()
        self.assertEqual(len(stdins), 10)
        self.assertTrue(all('这是待检查的回复。' in s for s in stdins))
        self.assertEqual(set(models), {'haiku'})

    def test_rewrite_runs_the_configured_command(self):
        self.use()
        self.assertEqual(zh_check.rewrite('要改写的原文。'), ('要改写的原文。', []))
        stdins, models = self.received()
        self.assertEqual(len(stdins), 1)
        self.assertIn('要改写的原文。', stdins[0])
        self.assertEqual(models, ['haiku'])

    def test_non_zero_exit_raises_runtime_error(self):
        self.use('fail')
        with self.assertRaisesRegex(RuntimeError, 'boom'):
            zh_check.rewrite('要改写的原文。')
        with self.assertRaises(RuntimeError):
            zh_check.check_all('这是待检查的回复。')


if __name__ == '__main__':
    unittest.main()
