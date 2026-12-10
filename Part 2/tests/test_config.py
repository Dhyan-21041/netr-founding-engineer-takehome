import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.config import load_local_env

class ConfigTests(unittest.TestCase):
    def test_loads_values_without_overwriting_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '.env'
            path.write_text("EXISTING=file-value\nNEW_KEY='local-value'\nEMPTY=\n")
            with patch.dict(os.environ, {'EXISTING':'shell-value'}, clear=True):
                load_local_env(path)
                self.assertEqual(os.environ['EXISTING'], 'shell-value')
                self.assertEqual(os.environ['NEW_KEY'], 'local-value')
                self.assertNotIn('EMPTY', os.environ)
