"""Launcher used by 'Start with Windows' (and fine to double-click): runs Ulukun without a console."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

from ulukun.__main__ import main  # noqa: E402

sys.exit(main())
