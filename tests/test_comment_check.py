import io
import unittest
from contextlib import redirect_stdout

from ig import cli
from ig.comment_check import check


class CommentCheckTest(unittest.TestCase):
    def test_on_voice_drafts_pass(self):
        for c in ["sprue still on and it already looks done", "cuttlebone or lost wax on this one",
                  "item: cuff. slot: left wrist. effect: everything else goes quiet", "\U0001F5A4"]:
            self.assertEqual(check(c), [], c)

    def test_generic_and_mechanical_rules(self):
        problems = " | ".join(check("Love this!! \U0001F525 #jewelry..."))
        for word in ["emoji", "exclamation", "capitals", "'love this'", "hashtag", "ellipsis"]:
            self.assertIn(word, problems)

    def test_heart_only_alone(self):
        self.assertTrue(any("on its own" in p for p in check("clean \U0001F5A4")))

    def test_self_promo_and_tags_only_flagged_on_other_posts(self):
        self.assertTrue(check("DM us for collab @someone"))
        self.assertEqual(check("we do. DM us what you're picturing", reply=True), [])
        self.assertEqual(check("@sam it's on the site, link in bio", reply=True), [])

    def test_holds_and_third_person(self):
        self.assertTrue(check("find us at wolf & badger"))
        self.assertTrue(check("we do it in gold", reply=True))
        self.assertTrue(check("bad without reason approves"))

    def test_length(self):
        self.assertTrue(check(" ".join(["word"] * 21)))

    def test_words_inside_other_words_pass(self):
        self.assertEqual(check("goldfinch on a fire escape"), [])

    def test_cli_exit_codes(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["comment-check", "pour day is the only day"]), 0)
            self.assertEqual(cli.main(["comment-check", "so good!"]), 1)


if __name__ == "__main__":
    unittest.main()
