"""Carries in a store, on the extractor's fixture: a review of version A's `double`, stale in
version B, carried by the bridge of tests/vectors/fixture-bridges (version A's `double` rebuilt in B,
proved equal to B's)."""
from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from evidence_core import Dataset, with_id
from evidence_core import records as rec
from evidence_core import store as sto

from evidence_store.cli import main

V = Path(__file__).parent / "vectors"
A = Dataset.load(V / "fixture-a")
BOT = "ltb-bridges[bot]"


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(argv))
    return code, out.getvalue()


class CarriesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        config = sto.default_config("owner/lib", "Fixture", "Fixture")
        config["bridges"] = [{"repo": "test/fixture", "datasets": {"tag": "dataset-{commit12}"}}]
        config["carrier"] = {"kind": "github", "id": BOT}
        self.store = sto.Store.init(self.repo / "evidence", config)
        review = {"schema": rec.SCHEMA, "kind": "review", "verdict": "accept", "rubric": "ltb-rubric/1",
                  "subject": rec.subject_from_decl(A.by_name["Fixture.double"], A),
                  "by": {"kind": "person", "identity": {"kind": "github", "id": "tester"}},
                  "at": "2026-09-25T10:00:00Z"}
        self.review = with_id(review)
        self.store.add([self.review])
        git = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], check=True, capture_output=True)
        self.git = git
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "review")

    def tearDown(self):
        self.tmp.cleanup()

    def test_carry_and_check(self):
        store = str(self.repo / "evidence")
        code, out = run("carries", "--store", store, "--dataset", str(V / "fixture-b"),
                        "--bridges-dataset", str(V / "fixture-bridges"), "--write")
        self.assertEqual(code, 0, out)
        self.assertIn("1 carries added", out)
        [c] = [r for r in sto.Store.load(store).records if r["kind"] == "carry"]
        self.assertEqual((c["target"], c["by"]["identity"]["id"]), (self.review["id"], BOT))
        # once carried, nothing more to carry
        self.assertIn("0 carries", run("carries", "--store", store, "--dataset", str(V / "fixture-b"),
                                       "--bridges-dataset", str(V / "fixture-bridges"))[1])
        check = ("check", "--repo-dir", str(self.repo), "--base", "HEAD",
                 "--bridges-dataset", str(V / "fixture-bridges"))
        self.assertEqual(run(*check, "--author", BOT)[0], 0)
        code, out = run(*check, "--author", "someone")
        self.assertEqual(code, 1)
        self.assertIn("but the change is by someone", out)

    def test_a_restored_carry(self):
        """A review of A's `double_triple`, which reads the same in B but rests on `double`: carried
        through `double`'s bridge, its hash with `double` restored being A's (fixture-restored)."""
        review = {"schema": rec.SCHEMA, "kind": "review", "verdict": "accept", "rubric": "ltb-rubric/1",
                  "subject": rec.subject_from_decl(A.by_name["Fixture.double_triple"], A),
                  "by": {"kind": "person", "identity": {"kind": "github", "id": "tester"}},
                  "at": "2026-09-25T11:00:00Z"}
        store = str(self.repo / "evidence")
        sto.Store.load(store).add([review])
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "another review")
        code, out = run("carries", "--store", store, "--dataset", str(V / "fixture-b"),
                        "--bridges-dataset", str(V / "fixture-restored"), "--write")
        self.assertEqual(code, 0, out)
        carries = {r["subject"]["name"]: r for r in sto.Store.load(store).records if r["kind"] == "carry"}
        c = carries["Fixture.double_triple"]
        self.assertEqual((c["relation"], c["via"]["bridges"]), ("eq", ["Fixture.Bridges.FromA.bridge.Fixture.double"]))
        code, out = run("check", "--repo-dir", str(self.repo), "--base", "HEAD", "--author", BOT,
                        "--bridges-dataset", str(V / "fixture-restored"))
        self.assertEqual(code, 0, out)

    def test_the_carries_workflow(self):
        """With an App as carrier, the workflow takes its token; with github-actions[bot], none is needed."""
        store = self.repo / "evidence"
        wf = self.repo / ".github" / "workflows" / "evidence-carries.yml"
        for carrier, app in ((BOT, True), ("github-actions[bot]", False)):
            config = json.loads((store / "store.json").read_text())
            config["carrier"]["id"] = carrier
            (store / "store.json").write_text(json.dumps(config))
            self.assertEqual(run("init", "--repo", "owner/lib", "--root", "Fixture", "--dir", str(self.repo),
                                 "--ref", "v0")[0], 0)
            text = wf.read_text()
            self.assertEqual(("create-github-app-token" in text, "contents: write" in text), (app, not app))

    def test_a_forged_carry_is_refused(self):
        store = str(self.repo / "evidence")
        run("carries", "--store", store, "--dataset", str(V / "fixture-b"),
            "--bridges-dataset", str(V / "fixture-bridges"), "--write")
        path = next(p for p in (self.repo / "evidence").rglob("*.jsonl") if '"carry"' in p.read_text())
        rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
        forged = [dict(r, via=dict(r["via"], theorem="Fixture.Bridges.FromA.goal.Fixture.double")) if r["kind"] == "carry" else r
                  for r in rows]
        path.write_text("".join(json.dumps(rec.with_id({k: v for k, v in r.items() if k != "id"})) + "\n" for r in forged))
        code, out = run("check", "--repo-dir", str(self.repo), "--base", "HEAD", "--author", BOT,
                        "--bridges-dataset", str(V / "fixture-bridges"))
        self.assertEqual(code, 1)
        self.assertIn("is not a bridge", out)


if __name__ == "__main__":
    unittest.main()
