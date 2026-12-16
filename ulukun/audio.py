"""System audio (WASAPI loopback) analysis for audio-reactive effects."""
from __future__ import annotations

import threading

import numpy as np

BANDS = 24


class AudioAnalyzer:
    def __init__(self) -> None:
        self.bands = np.zeros(BANDS, np.float32)   # 0..1, log-spaced low -> high
        self.level = 0.0                            # 0..1 overall loudness
        self.bass = self.mid = self.treble = 0.0
        self.beat = 0.0                             # 1 on a bass hit, decays
        self.error: str | None = None
        self._users = 0
        self._running = False
        self._peak = np.full(BANDS, 1e-3, np.float32)
        self._bass_avg = 0.0
        self._thread: threading.Thread | None = None

    def acquire(self) -> None:
        self._users += 1
        if not self._running:
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="audio", daemon=True)
            self._thread.start()

    def release(self) -> None:
        self._users = max(0, self._users - 1)
        if self._users == 0:
            self._running = False

    def _loop(self) -> None:
        try:
            import pyaudiowpatch as pyaudio
            pa = pyaudio.PyAudio()
            dev = pa.get_default_wasapi_loopback()
            rate = int(dev["defaultSampleRate"])
            ch = dev["maxInputChannels"]
            chunk = 1024
            stream = pa.open(format=pyaudio.paFloat32, channels=ch, rate=rate, input=True,
                             input_device_index=dev["index"], frames_per_buffer=chunk)
        except Exception as e:
            self.error = f"Audio capture failed: {e}"
            self._running = False
            return
        self.error = None
        freqs = np.fft.rfftfreq(chunk, 1 / rate)
        edges = np.geomspace(40, min(16000, rate / 2 - 1), BANDS + 1)
        idx = [np.where((freqs >= edges[i]) & (freqs < edges[i + 1]))[0] for i in range(BANDS)]
        win = np.hanning(chunk).astype(np.float32)
        try:
            while self._running:
                try:
                    data = stream.read(chunk, exception_on_overflow=False)
                except OSError:
                    continue
                x = np.frombuffer(data, np.float32).reshape(-1, ch).mean(axis=1)
                if len(x) < chunk:
                    continue
                spec = np.abs(np.fft.rfft(x * win))
                b = np.array([spec[i].mean() if len(i) else 0.0 for i in idx], np.float32)
                b = np.log1p(b * 4)
                # auto-gain: slowly decaying per-band peak
                self._peak = np.maximum(self._peak * 0.995, b)
                norm = np.clip(b / (self._peak + 1e-3), 0, 1)
                self.bands = np.maximum(norm, self.bands * 0.8)      # fast attack, smooth decay
                lvl = float(np.sqrt((x ** 2).mean()))
                self.level = max(min(1.0, lvl * 6), self.level * 0.85)
                self.bass = float(norm[:5].mean())
                self.mid = float(norm[5:14].mean())
                self.treble = float(norm[14:].mean())
                if self.bass > self._bass_avg * 1.35 and self.bass > 0.45:
                    self.beat = 1.0
                else:
                    self.beat *= 0.85
                self._bass_avg = self._bass_avg * 0.95 + self.bass * 0.05
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()
            self.bands[:] = 0
            self.level = self.bass = self.mid = self.treble = self.beat = 0.0
