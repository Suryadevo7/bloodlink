"""Entry point: python src/generate.py  -> builds the synthetic warehouse."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bloodlink.generate import main  # noqa: E402

if __name__ == "__main__":
    main()
