"""Quick checks on the made-up sample chats. No GPU, no model, no internet.   python -m unittest discover tests"""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(config, *cmd, text=""):
    env = {**os.environ, "GROUPCHAT_CONFIG": config, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, *cmd], cwd=HERE, env=env, input=text, capture_output=True, text=True, encoding="utf-8")


class Sample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.config = os.path.join(cls.tmp.name, "config.json"); cls.out = os.path.join(cls.tmp.name, "dataset")
        # enter keeps a name; "samwise" on Discord is Sam; Riley is left at the suggestion but not imitated
        cls.ask = run(cls.config, "people.py", "sample", text="\n\n\nSam\n\n\nalex\nSam, Jordan, Alex\n")
        cls.made = run(cls.config, "prepare.py", "sample", cls.out)
        if cls.ask.returncode or cls.made.returncode: raise AssertionError(cls.ask.stderr + cls.made.stderr)
        with open(os.path.join(cls.out, "train.jsonl"), encoding="utf-8") as f: cls.rows = [json.loads(l) for l in f]
        cls.text = "".join(s for r in cls.rows for s, _ in r["segments"])

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def test_accounts_are_merged(self):
        with open(self.config, encoding="utf-8") as f: c = json.load(f)
        self.assertEqual(c["you"], "Alex"); self.assertEqual(sorted(c["people"]["Sam"]), ["2002", "user1002"]); self.assertNotIn("Riley", c["imitate"])

    def test_private_info_is_removed(self):
        for secret in ("555-010-4477", "desk@example.com", "https://"): self.assertNotIn(secret, self.text)
        for tag in ("[phone]", "[email]", "[link]"): self.assertIn(tag, self.text)

    def test_gifs_keep_their_name(self):
        self.assertIn("[gif: cat crying sad]", self.text); self.assertIn("[gif: this is fine dog]", self.text)

    def test_others_are_read_but_not_learned(self):
        riley = [t for r in self.rows for s, t in r["segments"] if s.startswith("Riley:")]
        self.assertTrue(riley); self.assertFalse(any(riley))

    def test_one_on_one_and_group(self):
        heads = {r["segments"][0][0].split(" | ")[0] for r in self.rows}
        self.assertEqual(heads, {"[Telegram group", "[Discord DM"})

    def test_quotes_of_people_who_said_no_are_not_learned(self):
        for r in self.rows:
            for s, learn in r["segments"]:
                if learn: self.assertNotIn("(to Riley", s)

    def test_strangers_never_share_a_name_with_someone_imitated(self):
        r = run(self.config, "-c", "import prepare; print(prepare.stranger('Sam Smith')); print(prepare.stranger('kim@mail.com'))")
        self.assertEqual(r.stdout.split("\n")[:2], ["Sam 2", "kim"], r.stderr)

    def test_filter(self):
        cases = {"password: sunflower": "sunflower", "PIN: 1234": "1234", "123 5th Ave": "5th", "call 2125550000": "2125550000", "HTTPS://example.org/private": "example",
                 "discord.gg/abc123": "abc123", "+44 20 7946 0958": "7946", "my email is a.b@c.co": "a.b@"}
        code = "import json, prepare as p, sys; print(json.dumps([p.scrub(p.URL.sub('[link]', t), bool(p.PASSWORD_TALK.search(t)), []) for t in json.loads(sys.argv[1])]))"
        r = run(self.config, "-c", code, json.dumps([*cases, "password is wrong", "it cost 1500000"]))
        *got, a, b = json.loads(r.stdout)
        for text, (case, secret) in zip(got, cases.items()): self.assertNotIn(secret, text, case)
        self.assertEqual((a, b), ("password is wrong", "it cost 1500000"))

    def test_cleanup_never_leaves_the_project(self):
        import shutil
        sys.path.insert(0, HERE); import run as pipeline
        with tempfile.TemporaryDirectory() as t:
            outside, home = os.path.join(t, "outside"), os.path.join(t, "home"); os.makedirs(os.path.join(outside, "full")); os.makedirs(os.path.join(home, "work")); old, pipeline.HERE = pipeline.HERE, home
            try:
                link = os.path.join(home, "work", "models"); subprocess.run(["cmd", "/c", "mklink", "/J", link, outside], check=True, capture_output=True)
                pipeline.remove(os.path.join(link, "full")); self.assertTrue(os.path.isdir(os.path.join(outside, "full")))      # reached through a link: left alone
                pipeline.remove(link); self.assertFalse(os.path.exists(link)); self.assertTrue(os.path.isdir(os.path.join(outside, "full")))      # the link itself: only unlinked
            finally: pipeline.HERE = old

    def test_every_update_of_every_pass_is_counted(self):
        import math, random, types
        with open(os.path.join(HERE, "train.py"), encoding="utf-8") as f: src = f.read()
        ns = dict(a=types.SimpleNamespace(batch_tokens=2048), random=random); exec(src[src.index("def batches("):src.index("def collate(")], ns)
        rows = [([0] * n,) for n in (1010, 1030) * 4]; passes = [math.ceil(len(ns["batches"](rows, random.Random(100 + e))) / 3) for e in range(4)]
        step, seen = 0, 0
        while step < sum(passes):                        # the same walk train.py does
            ep, done = 0, step
            while done >= passes[ep]: done -= passes[ep]; ep += 1
            for _ in range(done * 3, len(ns["batches"](rows, random.Random(100 + ep))), 3): step += 1
            seen += 1; self.assertLess(seen, 10, "the training loop hangs")

    def test_wrong_quotes_are_fixed(self):
        code = ("import argparse, chat; c = chat.Chat(argparse.Namespace(who='anyone', scene='', year='2026', temp=.8, tries=1, model='x', url='x')); "
                "c.lines = ['Sam: every free couch has a ghost in it']; "
                "print(c.fix_quote('Jordan (to Sam: \"every couch has a ghost\"): true')); print(c.fix_quote('Jordan (to Sam: \"i love taxes\"): what'))")
        r = run(self.config, "-c", code); self.assertEqual(r.stdout.split("\n")[:2], ['Jordan (to Sam: "every free couch has a ghost in it"): true', "Jordan: what"], r.stderr)


if __name__ == "__main__":
    unittest.main()
