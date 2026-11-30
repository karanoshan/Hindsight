"""finalise.py - merge raw export parts, attach English translations, rebuild text, download images.

  py finalise.py               # images + video thumbnails
  py finalise.py --videos      # also download the .mp4 files

Reads export/raw_*.json (+ export/translations.json), writes export/bookmarks.json and export/media/.
The logic lives in hindsight/finalise.py so the web UI's "Sync from X" can run it too.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hindsight.finalise import finalise  # noqa: E402

if __name__ == "__main__":
    finalise(Path(__file__).parent / "export", videos="--videos" in sys.argv)
