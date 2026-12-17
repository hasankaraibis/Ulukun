"""Launcher for the `ulukun` command, e.g.  python run_cli.py status"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ulukun.cli import main  # noqa: E402

sys.exit(main())
