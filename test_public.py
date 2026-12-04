import tempfile
import unittest
from pathlib import Path
import media_extract as m

def record(kind, payload, tick=1000, flag=0xffffffff):
    return m.HEADER.pack(kind, len(payload), 0, tick, flag) + payload

KEY = m.START + b'\x67\x4d' + m.START + b'\x68\x01' + m.START + b'\x65\x01'
PRED = m.START + b'\x41\x01'

class PublicTests(unittest.TestCase):
    def test_record_boundaries(self):
        data = record(1, KEY) + record(0, PRED, 101000) + record(3, bytes(1280), 1000)
        records = m.parse(data)
        self.assertEqual([r[1] for r in records], [1, 0, 3])
        self.assertEqual(sum(r[2] + m.HEADER.size for r in records), len(data))
    def test_invalid_records(self):
        for data in (b'', record(1, KEY)[:-1], record(2, KEY),
                     record(1, KEY, flag=0), record(1, b'bad'),
                     record(1, KEY) + record(3, bytes(2))):
            with self.subTest(data_length=len(data)):
                with self.assertRaises(m.FormatError):
                    m.parse(data)
    def test_counter_wrap(self):
        records = m.parse(record(1, KEY, 0xfffffff0) + record(0, PRED, 0x10))
        self.assertEqual(m.clock_series(records), [0xfffffff0, 0x100000010])
    def test_raw_extract_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'sample.media'
            data = record(1, KEY) + record(0, PRED, 101000)
            source.write_bytes(data)
            out = root / 'out'
            out.mkdir()
            m.extract(source, out, True)
            video = out / 'sample' / 'video.h264'
            self.assertEqual(video.read_bytes(), KEY + PRED)
            with self.assertRaises(FileExistsError):
                m.extract(source, out, True)
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(video.read_bytes(), KEY + PRED)

if __name__ == '__main__':
    unittest.main()
