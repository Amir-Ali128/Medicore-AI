"""Windows lock and local-only voice preparation regression tests."""
import asyncio
import hashlib
from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.core import config
from app.domain import clinical_voice
from app.infrastructure import voice_model_provisioning as provision


class LocalVoiceStartupTests(unittest.TestCase):
    def test_windows_lock_without_fcntl(self):
        calls = []

        def locking(fd, operation, length):
            calls.append((operation, length, os.lseek(fd, 0, os.SEEK_CUR)))

        windows_api = SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=locking)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / '.prepare.lock'
            with patch.object(provision, '_WINDOWS', True), patch.dict(sys.modules, {'msvcrt': windows_api}):
                with provision._model_file_lock(target):
                    self.assertEqual(target.stat().st_size, 1)
            self.assertEqual(calls, [(2, 1, 0), (0, 1, 0)])

    def test_missing_local_assets_never_download(self):
        data = b'synthetic model'
        manifest = {'model.bin': (len(data), hashlib.sha256(data).hexdigest())}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(provision, 'BUNDLED_MODEL_DIR', root), \
                 patch.object(provision, 'MODEL_FILES', manifest), \
                 patch.object(config, 'get_settings', return_value=SimpleNamespace(local_only=True, clinical_voice_model_path=None)), \
                 patch.object(provision, 'urlopen') as network, \
                 patch.object(clinical_voice.recognizer, 'prepare') as prepare:
                with self.assertRaises(provision.VoicePreparationError):
                    asyncio.run(provision.prepare_offline_voice())
                network.assert_not_called()
                prepare.assert_not_called()
                self.assertFalse((root / provision.READY_FILE).exists())

    def test_cached_local_assets_prepare_without_download(self):
        data = b'synthetic model'
        manifest = {'model.bin': (len(data), hashlib.sha256(data).hexdigest())}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'model.bin').write_bytes(data)
            with patch.object(provision, 'BUNDLED_MODEL_DIR', root), \
                 patch.object(provision, 'MODEL_FILES', manifest), \
                 patch.object(config, 'get_settings', return_value=SimpleNamespace(local_only=True, clinical_voice_model_path=None)), \
                 patch.object(provision, 'urlopen') as network, \
                 patch.object(clinical_voice.recognizer, 'prepare') as prepare:
                self.assertEqual(asyncio.run(provision.prepare_offline_voice()), 'bundled-multilingual-tiny')
                network.assert_not_called()
                prepare.assert_called_once_with(str(root))
                self.assertTrue((root / provision.READY_FILE).exists())
