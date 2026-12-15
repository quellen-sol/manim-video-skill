#!/usr/bin/env python3
"""Unit tests for the cross-platform wrapper (scripts/render_in_container.py) and installer
(install.py) that need no Docker: Windows path forms for docker bind mounts, argument parsing,
the image source hash (must equal the shell pipeline the image label was made with), and the
installer's link/junction/copy logic in a temporary HOME.

Run: python3 tests/test_wrapper.py      (stdlib unittest; Linux, macOS or Windows)
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "manim-video"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ric = load("render_in_container", SKILL / "scripts" / "render_in_container.py")
inst = load("install_skill", ROOT / "install.py")


class WindowsPaths(unittest.TestCase):
    CASES = [
        (r"C:\Users\me\jobs\demo", "C:/Users/me/jobs/demo"),
        (r"c:\Users\me\jobs\demo\\", "C:/Users/me/jobs/demo"),
        ("C:/Users/me/jobs/demo", "C:/Users/me/jobs/demo"),
        (r"D:\\", "D:/"),
        ("D:", "D:/"),
        (r"C:\Users\Jane Doe\My Videos\job 1", "C:/Users/Jane Doe/My Videos/job 1"),
        (r"\\?\C:\Users\me\very\long\path", "C:/Users/me/very/long/path"),
        ("/c/Users/me/jobs/demo", "C:/Users/me/jobs/demo"),            # MSYS / Git Bash
        ("/cygdrive/e/work/job", "E:/work/job"),                       # Cygwin
        (r"C:\Users\me\\\jobs\\demo", "C:/Users/me/jobs/demo"),
        (r"C:\Users\me\café\job", "C:/Users/me/café/job"),
    ]
    REFUSED = [
        r"\\wsl$\Ubuntu\home\me\job",
        r"\\wsl.localhost\Ubuntu-24.04\home\me\job",
        r"\\fileserver\share\job",
        r"\\?\UNC\fileserver\share\job",
        r"jobs\demo",
        "/home/me/job",
    ]

    def test_converted(self):
        for src, want in self.CASES:
            with self.subTest(src=src):
                self.assertEqual(ric.to_docker_path(src, windows=True), want)

    def test_refused(self):
        for src in self.REFUSED:
            with self.subTest(src=src):
                with self.assertRaises(ric.PathError):
                    ric.to_docker_path(src, windows=True)

    def test_posix_unchanged(self):
        for p in ("/home/me/job", "/mnt/c/Users/me/job", "/Users/me/My Job"):
            self.assertEqual(ric.to_docker_path(p, windows=False), p)


class Args(unittest.TestCase):
    def test_render(self):
        o = ric.parse_args(["jobs/x", "--quality", "final", "--workers", "4", "--no-build"])
        self.assertEqual((o["job"], o["quality"], o["workers"], o["no_build"], o["action"]),
                         ("jobs/x", "final", "4", True, "render"))

    def test_frames_passthrough(self):
        o = ric.parse_args(["jobs/x", "--frames", "--at", "1.5,3", "--count", "4"])
        self.assertEqual(o["action"], "frames")
        self.assertEqual(o["frame_args"], ["--at", "1.5,3", "--count", "4"])

    def test_errors(self):
        for bad in (["j", "--quality", "4k"], ["j", "--still", "x"], ["j", "k"], ["j", "--bogus"],
                    ["j", "--workers", "many"]):
            with self.subTest(args=bad):
                with self.assertRaises(ric.Exit) as cm:
                    ric.parse_args(bad)
                self.assertEqual(cm.exception.code, 2)


class NewActions(unittest.TestCase):
    def test_join_and_small(self):
        o = ric.parse_args(["--join", "proj", "proj/ch1", "proj/ch2", "--small", "10"])
        self.assertEqual((o["action"], o["job"], o["joins"], o["small"]), ("join", "proj", ["proj/ch1", "proj/ch2"], "10"))
        o = ric.parse_args(["jobs/x", "--small", "9.5"])
        self.assertEqual((o["action"], o["small"]), ("small", "9.5"))
        self.assertEqual(ric.parse_args(["jobs/x", "--lint"])["action"], "lint")
        for bad in (["j", "--small", "zero"], ["j", "--small", "-1"], ["j", "--geometry", "--small", "5"]):
            with self.subTest(args=bad):
                with self.assertRaises(ric.Exit):
                    ric.parse_args(bad)

    def test_compose_shared_read_only(self):
        text = (SKILL / "docker" / "compose.shared.yml").read_text()
        self.assertIn("read_only: true", text)
        self.assertIn("target: /shared", text)


class NarrationLint(unittest.TestCase):
    SCENE = """
from narration_script import line
class Explainer(Scene):
    def say(self, beat, **kw):
        return self.voiceover(text=line(beat))
    def construct(self):
        with self.voiceover(text=line("intro")) as t: pass
        with self.say("middle") as t: pass
        with self.say("typo") as t: pass
"""

    def job(self, beats, scene=SCENE, extra=None):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        (d / "scene.py").write_text(scene)
        n = {"enabled": True, "script": {"beats": [{"id": b, "text": "one two three four five"} for b in beats]}}
        (d / "job.json").write_text(__import__("json").dumps({"scene": "Explainer", "narration": n, **(extra or {})}))
        return d

    def test_missing_and_unused(self):
        errors, notes = ric.lint_narration(self.job(["intro", "middle", "spare"]))
        self.assertEqual(len(errors), 1)
        self.assertIn("typo", errors[0])
        self.assertTrue(any("spare" in n for n in notes))
        self.assertTrue(any("15 words" in n for n in notes))

    def test_clean_and_silent(self):
        self.assertEqual(ric.lint_narration(self.job(["intro", "middle", "typo"]))[0], [])
        d = self.job([])
        (d / "job.json").write_text('{"scene": "Explainer"}')
        self.assertEqual(ric.lint_narration(d), ([], []))

    def test_duplicates(self):
        errors, _ = ric.lint_narration(self.job(["intro", "intro", "middle", "typo"]))
        self.assertTrue(any("duplicate" in e for e in errors))


class TextLint(unittest.TestCase):
    """manim_qa.text_problems is pure; load it without importing manim."""
    @classmethod
    def setUpClass(cls):
        import re
        src = (SKILL / "scripts" / "manim_qa.py").read_text()
        code = src[src.index("ASCII_MINUS ="):src.index("\n\ndef _strings")]
        ns = {"re": re}
        exec(code, ns)
        cls.tp = staticmethod(ns["text_problems"])

    def test_flags(self):
        for s in ("E = -0.32", "-13.61 eV", "(-1)", "with ψ_T", "x_1", "e^x", "1.3e-4", "1.6e+00", "2E5"):
            with self.subTest(s=s):
                self.assertTrue(self.tp(s))

    def test_clean(self):
        for s in ("−13.6 eV", "well-known", "re-run", "2-3 nm", "r²R²", "1s, 2s", "ψₜ", "13.6eV", "e-mail", "0.00013"):
            with self.subTest(s=s):
                self.assertEqual(self.tp(s), [])


class SourceHash(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "needs a POSIX shell with sha256sum")
    def test_matches_shell_pipeline(self):
        files = ["docker/Dockerfile", "docker/requirements.lock", "docker/manim_job.py"]
        files += sorted((p.name for p in (SKILL / "scripts").glob("*.py") if p.name != "render_in_container.py"),
                        key=str.encode)
        cmd = "cat " + " ".join(f"'{f}'" if f.startswith("docker/") else f"'scripts/{f}'" for f in files) \
              + " | sha256sum | cut -c1-16"
        out = subprocess.run(["sh", "-c", cmd], cwd=SKILL, capture_output=True, text=True,
                             env=dict(os.environ, LC_ALL="C")).stdout.strip()
        self.assertEqual(ric.source_sha(), out)

    def test_source_sha_cli(self):
        out = subprocess.run([sys.executable, str(SKILL / "scripts" / "render_in_container.py"), "--source-sha"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout.strip(), ric.source_sha())

    def test_wrapper_not_in_image_context(self):
        lines = (SKILL / ".dockerignore").read_text().splitlines()
        self.assertIn("scripts/render_in_container.py", lines)
        self.assertGreater(lines.index("scripts/render_in_container.py"), lines.index("!scripts/*.py"))


class PullFirst(unittest.TestCase):
    """A missing or stale image is pulled first (tag = source hash), then built if that fails."""

    def runner(self, label, pull_ok):
        r = ric.Runner.__new__(ric.Runner)
        r.docker, r.image, r.no_build, r.calls = "docker", "manim-video:local", False, []
        r.pull_image = lambda required: r.calls.append(("pull", required)) or pull_ok
        r.build_image = lambda: r.calls.append(("build",))
        self.label = label
        return r

    def setUp(self):
        self.saved = ric.image_label, ric.source_sha
        ric.image_label = lambda docker, image: self.label
        ric.source_sha = lambda: "want"

    def tearDown(self):
        ric.image_label, ric.source_sha = self.saved

    def test_order(self):
        for label, pull_ok, calls in [
            (None, True, [("pull", False)]),                    # missing: pulled
            (None, False, [("pull", False), ("build",)]),       # missing, not published: built
            ("old", True, [("pull", False)]),                   # stale: pulled
            ("old", False, [("pull", False), ("build",)]),      # stale, not published: built
            ("want", True, []),                                 # current: nothing
            ("<no value>", True, []),                           # unlabelled custom image: left alone
        ]:
            with self.subTest(label=label, pull_ok=pull_ok):
                r = self.runner(label, pull_ok)
                r.ensure_image()
                self.assertEqual(r.calls, calls)

    def test_no_build_neither_pulls_nor_builds(self):
        r = self.runner("old", True)
        r.no_build = True
        r.ensure_image()
        self.assertEqual(r.calls, [])
        r = self.runner(None, True)
        r.no_build = True
        with self.assertRaises(ric.Exit) as cm:
            r.ensure_image()
        self.assertEqual(cm.exception.code, 3)

    def test_pull_from(self):
        saved = os.environ.pop("MANIM_PULL_FROM", None)
        try:
            self.assertEqual(ric.pull_from(), "ghcr.io/quellen-sol/manim-video")
            for off in ("", "none", "NONE", " off "):
                os.environ["MANIM_PULL_FROM"] = off
                self.assertIsNone(ric.pull_from(), off)
            os.environ["MANIM_PULL_FROM"] = "ghcr.io/someone/manim-video"
            self.assertEqual(ric.pull_from(), "ghcr.io/someone/manim-video")
        finally:
            os.environ.pop("MANIM_PULL_FROM", None)
            if saved is not None:
                os.environ["MANIM_PULL_FROM"] = saved

    def test_actions_parse(self):
        for a in ("--pull", "--source-sha", "--build"):
            self.assertEqual(ric.parse_args([a])["action"], a[2:])

    def test_workflow_paths_cover_the_hash(self):
        """The image workflow must run whenever a file in the source hash changes."""
        import fnmatch
        wf = (ROOT / ".github" / "workflows" / "image.yml").read_text().splitlines()
        start = wf.index("    paths:")
        pats = []
        for line in wf[start + 1:]:
            if not line.startswith("      - "):
                break
            pats.append(line[8:].strip())
        hashed = ["docker/Dockerfile", "docker/requirements.lock", "docker/manim_job.py"]
        hashed += [f"scripts/{p.name}" for p in (SKILL / "scripts").glob("*.py") if p.name != "render_in_container.py"]
        for f in hashed + [".dockerignore"]:
            path = f"skills/manim-video/{f}"
            ok = any(fnmatch.fnmatchcase(path, pat.replace("**", "*")) for pat in pats)
            self.assertTrue(ok, f"{path} is not covered by the image workflow's paths: {pats}")


tts = load("narration_tts", SKILL / "scripts" / "narration_tts.py")


class PiperSettings(unittest.TestCase):
    """The opt-in Piper engine: engine and voice resolution, and where the wrapper finds voices."""
    KEYS = ("MANIM_TTS", "PIPER_VOICE", "PIPER_VOICES_DIR", "MANIM_VIDEO_HOME", "HOME", "XDG_DATA_HOME")

    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in self.KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        os.environ["HOME"] = str(self.home)

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()

    def voice(self, d: Path, name: str, config: bool = True) -> None:
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.onnx").write_bytes(b"x")
        if config:
            (d / f"{name}.onnx.json").write_text("{}")

    def test_engine(self):
        self.assertEqual(tts.engine(), "kokoro")                 # Kokoro stays the default
        os.environ["MANIM_TTS"] = "Piper"
        self.assertEqual(tts.engine(), "piper")
        self.assertEqual(tts.engine("kokoro"), "kokoro")         # job.json wins over MANIM_TTS
        with self.assertRaises(tts.TTSError):
            tts.engine("espeak")

    def test_voice_names(self):
        self.assertEqual(tts.piper_voice_name(None), "en_US-hfc_female-medium")
        self.assertEqual(tts.piper_voice_name("af_heart"), "en_US-hfc_female-medium")   # a Kokoro voice
        self.assertEqual(tts.piper_voice_name("en_US-lessac-medium"), "en_US-lessac-medium")
        os.environ["PIPER_VOICE"] = "en_GB-alan-low"
        self.assertEqual(tts.piper_voice_name("af_heart"), "en_GB-alan-low")
        self.assertIn("lower quality than Kokoro", tts.PIPER_QUALITY_NOTE)

    def test_voice_dirs(self):
        if ric.IS_WINDOWS:
            self.skipTest("POSIX default locations")
        own = self.home / ".local" / "share" / "manim-video" / "piper-voices"
        stack = self.home / ".local" / "share" / "agent-stack" / "piper-voices"
        self.assertEqual(ric.piper_voice_dirs(), [own, stack])
        self.assertIsNone(ric.find_piper_voices())
        self.voice(stack, "en_US-lessac-medium")
        self.voice(own, "half-voice", config=False)              # .onnx without .onnx.json: not a voice
        self.assertEqual(ric.find_piper_voices(), stack.resolve())
        self.voice(own, "en_US-hfc_female-medium")
        self.assertEqual(ric.find_piper_voices(), own.resolve())
        self.assertEqual(ric.piper_voices(own), ["en_US-hfc_female-medium"])
        os.environ["PIPER_VOICES_DIR"] = str(self.home / "elsewhere")
        self.assertEqual(ric.piper_voice_dirs(), [self.home / "elsewhere"])
        self.assertIsNone(ric.find_piper_voices())               # an explicit directory is the only one

    def test_compose_overlay_mounts_read_only(self):
        text = (SKILL / "docker" / "compose.piper.yml").read_text()
        self.assertIn("read_only: true", text)
        self.assertIn("target: /piper-voices", text)
        self.assertNotIn("network", text.split("services:", 1)[1])   # Piper jobs keep network none


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, *args):
        return inst.main(list(args), home=self.home, quiet=True)

    def test_link_and_uninstall(self):
        self.assertEqual(self.run_install(), 0)
        for d in (".agents/skills", ".claude/skills"):
            link = self.home / d / "manim-video"
            self.assertTrue((link / "SKILL.md").is_file(), d)
            self.assertTrue(inst.is_link_like(link), d)
            self.assertEqual(Path(os.path.realpath(link)), SKILL.resolve())
        self.assertEqual(self.run_install(), 0)                      # idempotent
        self.assertEqual(self.run_install("--uninstall"), 0)
        for d in (".agents/skills", ".claude/skills"):
            self.assertFalse(os.path.lexists(self.home / d / "manim-video"))
        self.assertTrue(SKILL.joinpath("SKILL.md").is_file())       # the source is untouched

    def test_copy_mode(self):
        self.assertEqual(self.run_install("--copy", "--no-claude"), 0)
        dest = self.home / ".agents/skills/manim-video"
        self.assertFalse(inst.is_link_like(dest))
        self.assertTrue((dest / "SKILL.md").is_file())
        self.assertTrue((dest / inst.MARKER).is_file())
        self.assertFalse((dest / "scripts" / "__pycache__").exists())
        self.assertEqual(self.run_install("--copy", "--no-claude"), 0)   # refreshes its own copy
        self.assertEqual(self.run_install("--uninstall", "--no-claude"), 0)
        self.assertFalse(dest.exists())

    def test_never_touches_foreign_dir(self):
        foreign = self.home / ".claude/skills/manim-video"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("someone else's")
        self.assertEqual(self.run_install("--no-agents"), 1)
        self.assertEqual((foreign / "SKILL.md").read_text(), "someone else's")
        self.assertEqual(self.run_install("--no-agents", "--force"), 1)  # --force never replaces a real dir
        self.assertEqual(self.run_install("--uninstall", "--no-agents"), 0)
        self.assertTrue((foreign / "SKILL.md").is_file())

    def test_dry_run_changes_nothing(self):
        self.assertEqual(self.run_install("--dry-run"), 0)
        self.assertFalse((self.home / ".agents").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
