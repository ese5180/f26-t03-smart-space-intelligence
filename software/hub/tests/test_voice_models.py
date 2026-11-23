"""The voice models are read from this computer when they are here: given by name, every start asked Hugging Face first,
and the speech model's loader read the user's own cache whatever folder it was given (11/21)."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from s2i_hub.voice.worker import local_model


class LocalModels(unittest.TestCase):
    def snapshot(self, root, repo, name, files=("config.json", "model.safetensors")):
        folder = Path(root) / ("models--" + repo.replace("/", "--")) / "snapshots" / name
        folder.mkdir(parents=True)
        for file in files:
            (folder / file).write_text("{}", encoding="utf-8")
        return folder

    def test_the_folder_here_first_then_the_users_cache_then_the_name(self):
        repo = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
        with tempfile.TemporaryDirectory() as models, tempfile.TemporaryDirectory() as cache:
            with mock.patch.dict(os.environ, {"HF_HUB_CACHE": cache}):
                self.assertEqual(local_model(models, repo), repo, "nothing here: fetched by name")
                theirs = self.snapshot(cache, repo, "aaa")
                self.assertEqual(local_model(models, repo), str(theirs))
                self.snapshot(Path(models) / "hf", repo, "half", files=())   # an unfinished download is passed over
                self.snapshot(Path(models) / "hf", repo, "config", files=("config.json",))   # its config alone too
                self.assertEqual(local_model(models, repo), str(theirs))
                ours = self.snapshot(Path(models) / "hf", repo, "bbb")
                self.assertEqual(local_model(models, repo), str(ours))

    def test_the_newest_snapshot(self):
        repo = "Qwen/Qwen3-ASR-0.6B-hf"
        with tempfile.TemporaryDirectory() as models:
            old = self.snapshot(Path(models) / "hf", repo, "old")
            new = self.snapshot(Path(models) / "hf", repo, "new")
            stamp = time.time()
            os.utime(old, (stamp - 100, stamp - 100))
            os.utime(new, (stamp, stamp))
            with mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(Path(models) / "none")}):
                self.assertEqual(local_model(models, repo), str(new))


if __name__ == "__main__":
    unittest.main()
