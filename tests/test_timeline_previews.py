import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import timeline_previews as previews


class ContactSheets(unittest.TestCase):
    def test_cached_sheet_does_not_start_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'video.mp4'
            source.write_bytes(b'first')
            with patch.object(previews.threading, 'Thread') as worker:
                first = previews.contact_sheet(source, root, 10)
                (root / first['file']).write_bytes(b'cached image')
                cached = previews.contact_sheet(source, root, 10)
                self.assertTrue(cached['ready'])
                self.assertEqual(worker.call_count, 1)
                source.write_bytes(b'replacement media')
                changed = previews.contact_sheet(source, root, 10)
                self.assertNotEqual(first['file'], changed['file'])
            previews._active.clear()

    def test_invalid_duration_cannot_schedule_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'video.mp4'
            source.write_bytes(b'video')
            for duration in (0, -1, float('inf'), float('nan')):
                with self.assertRaises(ValueError):
                    previews.contact_sheet(source, Path(directory), duration)

    def test_queue_bound_preserves_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'video.mp4'
            source.write_bytes(b'video')
            previews._active.update(('a', 'b', 'c', 'd'))
            try:
                with patch.object(previews.threading, 'Thread') as worker:
                    result = previews.contact_sheet(source, Path(directory), 10)
                    self.assertFalse(result['ready'])
                    worker.assert_not_called()
            finally:
                previews._active.clear()
