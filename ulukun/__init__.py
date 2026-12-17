"""Ulukun: lights that follow your screen, your music or your mood."""
import os

# numpy would keep 32 MB ready for every processor core, for big matrices Ulukun never has
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "0.7.1"
