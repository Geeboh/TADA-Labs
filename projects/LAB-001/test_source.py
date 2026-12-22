import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import source


class SourceTests(unittest.TestCase):
    def test_read_only_stream_prevents_accidental_writes_and_detects_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "sources"
            root.mkdir()
            sample = root / "tile.bin"
            sample.write_bytes(b"terrain")
            with patch.dict(os.environ, {source.SOURCE_ROOT_ENV: str(root)}):
                def read(stream):
                    self.assertFalse(stream.writable())
                    with self.assertRaises(AttributeError):
                        stream.write(b"blocked")
                    return stream.read()


                self.assertEqual(source.run_read_only("tile.bin", read), b"terrain")

                def mutate(_stream):
                    sample.write_bytes(b"changed-content")

                with self.assertRaisesRegex(RuntimeError, "changed during operation"):
                    source.run_read_only("tile.bin", mutate)
                with self.assertRaises(ValueError):
                    source.run_read_only("../outside", read)


if __name__ == "__main__":
    unittest.main()
