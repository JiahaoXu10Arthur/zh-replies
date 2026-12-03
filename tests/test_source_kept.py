import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import zh_check


class SourceKeptTest(unittest.TestCase):
    def test_changes_that_lose_an_english_word_or_number_are_skipped(self):
        for src, dst in [('哪个 corner', '哪一段'), ('这个 diff 就是', '这次改动就是'), ('没写成文字的 convention', '没写成文字的约定'),
                         ('只改 upload 这一头', '只改 upload-logo 的校验'), ('等 10 秒', '等 100 秒'), ('看 CI 结果', '看 ci 结果')]:
            with self.subTest(src=src):
                self.assertFalse(zh_check.source_kept(src, dst))

    def test_changes_that_keep_every_token_are_applied(self):
        for src, dst in [('跑测试', '运行测试'), ('工作区', 'working tree'), ('再合，', '再 merge，'), ('用 upload.', '用 upload')]:
            with self.subTest(src=src):
                self.assertTrue(zh_check.source_kept(src, dst))

    def test_rewrite_skips_a_change_that_source_kept_rejects(self):
        answer = {'text': 'x', 'changes': [{'from': '哪个 corner', 'to': '哪一段', 'mechanism': 3}]}
        with mock.patch.object(zh_check, '_call', return_value=answer):
            text, changes = zh_check.rewrite('先看哪个 corner。')
        self.assertEqual((text, changes), ('先看哪个 corner。', []))


if __name__ == '__main__':
    unittest.main()
