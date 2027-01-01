"""Tests never read or change the settings of the person running them."""
import os
import tempfile

_settings = tempfile.TemporaryDirectory(prefix="openmagia-settings-")
os.environ["OPENMAGIA_SETTINGS_DIR"] = _settings.name
