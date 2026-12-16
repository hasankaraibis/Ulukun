"""Default automation settings (kept separate so config.py can import them without Qt)."""

AUTOMATION_DEFAULTS = {
    "auto_cinema": False,
    "video_apps": ["chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vlc.exe",
                   "mpc-hc64.exe", "mpc-hc.exe", "potplayermini64.exe", "potplayer.exe", "netflix.exe",
                   "video.ui.exe", "microsoft.media.player.exe", "wmplayer.exe"],
    "off_on_lock": False,
    "off_on_sleep": False,
    "off_on_monitor": False,
    "schedule": False,
    "schedule_start": "23:00",
    "schedule_end": "07:00",
    "schedule_mode": "rest",
}
