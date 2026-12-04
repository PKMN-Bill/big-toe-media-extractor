"""Synthetic AAC mux tests. No private recordings or Windows encoder needed."""
import struct
import tempfile
import unittest
from pathlib import Path
import media_extract as m
import windows_aac as a


def u32(*values):
    return struct.pack(">"+"I"*len(values),*values)


def fake_native_m4a(path):
    """Synthetic native-style sample tables, not decodable AAC audio."""
    ftyp=a.box(b"ftyp",b"isom"+u32(0)+b"isom")
    padding=bytes(8)
    payload=b"\x12\x34\x56\x78"
    mdat=a.box(b"mdat",padding+payload)
    off=len(ftyp)+8+len(padding)
    stbl=a.box(b"stbl",b"".join((
        a.box(b"stsd",u32(0,1)+a.box(b"mp4a",bytes(28))),
        a.box(b"stts",u32(0,1,1,1024)),
        a.box(b"stsc",u32(0,1,1,1,1)),
        a.box(b"stsz",u32(0,0,1,len(payload))),
        a.box(b"stco",u32(0,1,off)))))
    mdia=a.box(b"mdia",
        a.box(b"mdhd",u32(0,0,0,48000,1024,0))+
        a.box(b"hdlr",u32(0,0)+b"soun")+a.box(b"minf",stbl))
    tkhd=a.box(b"tkhd",u32(1,0,0,2,0,1024))
    path.write_bytes(ftyp+mdat+a.box(b"moov",a.box(b"trak",tkhd+mdia)))
    return payload


class AacMuxTests(unittest.TestCase):
    def test_invalid_boxes(self):
        for bad in (b"x",u32(4)+b"mdat",u32(100)+b"mdat"):
            with self.assertRaises(ValueError):
                list(a.boxes(bad))

    def test_signed_offsets_and_video_preservation(self):
        for offset in (-10000,10000,0):
            with self.subTest(offset=offset), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                pcm=root/"pcm.mp4"
                native=root/"native.m4a"
                out=root/"out.mp4"
                video=u32(2)+b"\x65\x80"
                m.make_movie(pcm,[(b"\x67\x4d\x00\x29",b"\x68\x01")],
                             [video],[1],[1],(1920,1080,0,1000,20000,100000),
                             [0],bytes(1600),offset)
                payload=fake_native_m4a(native)
                result=a.mux(pcm,native,out,offset,100000)
                self.assertEqual(result["encoded_frames"],1)
                data=out.read_bytes()
                moov=a.find(data,b"moov")[0]
                oldmoov=a.find(pcm.read_bytes(),b"moov")[0]
                self.assertEqual(a.track(moov,b"vide"),a.track(oldmoov,b"vide"))
                at=a.track(moov,b"soun")
                off=a.chunk(at)
                self.assertEqual(data[off:off+len(payload)],payload)
                mdat,p=a.find(data,b"mdat")
                self.assertEqual(data[p+8:off],video)
                edits=[b for k,b,_ in a.boxes(at) if k==b"edts"]
                self.assertEqual(bool(edits),offset>0)
                if edits:
                    elst=a.find(edits[0],b"elst")[0]
                    self.assertEqual(struct.unpack_from(">I",elst,8)[0],offset)
                before=data
                with self.assertRaises(FileExistsError):
                    a.mux(pcm,native,out,offset,100000)
                self.assertEqual(out.read_bytes(),before)


if __name__=="__main__":
    unittest.main()
