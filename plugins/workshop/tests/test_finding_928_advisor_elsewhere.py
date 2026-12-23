"""`workshop doctor` warns of an advisor in every pipeline a repo runs, not only those its config names."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import doctor
from workshop.pipeline import SHIPPED


class Finding(unittest.TestCase):
    def test_an_advisor_in_your_independent_review_or_analysis_pipeline_warns(self):
        folder = Path(tempfile.mkdtemp())
        for name, step in (("independent-review", "independent-review"), ("analysis", "investigate")):
            text = (SHIPPED / f"{name}.toml").read_text(encoding="utf-8")
            header = f"[step.{step}]"
            text = text.replace(header, f'{header}\nadvisor = "opus"') if header in text else f'{text}\n{header}\nadvisor = "opus"\n'
            (folder / f"{name}.toml").write_text(text, encoding="utf-8")
        checkout = Path(tempfile.mkdtemp())
        cfg = {"repos": {"r": {"path": str(checkout)}}}
        (checkout / ".git").mkdir()
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(folder), "WORKSHOP_REPOS": str(Path(tempfile.mkdtemp()))}), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=doctor.Result("x", True)):
            found = [r.name for r in doctor.doctor(cfg, launch=False)]
        self.assertIn("advisor independent-review.independent-review", found)
        self.assertIn("advisor analysis.investigate", found)


if __name__ == "__main__":
    unittest.main()
