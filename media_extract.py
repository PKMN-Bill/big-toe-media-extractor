#!/usr/bin/env python3
"""Offline extractor for the observed 24-byte Smart Life camera record layout.
Original implementation. Python 3.9+ standard library only.
Windows AAC playback copies use the built-in Windows PowerShell media API.
No third-party programs or network access are required.
Outputs are newly created; source is opened only in binary read mode.
"""
import argparse
import csv
import hashlib
import json
import os
import struct
import sys
import wave
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HEADER = struct.Struct('<IIQII')
MAX_FILE = 256 * 1024 * 1024
MAX_RECORD = 16 * 1024 * 1024
MAX_RECORDS = 250_000
START = b'\x00\x00\x00\x01'
CLOCK = 1_000_000  # inferred microsecond units, tested against wall clock
AUDIO_RATE = 8000  # inferred from 640 signed 16-bit values per ~80 ms

class FormatError(ValueError):
    pass

def check(condition, message):
    if not condition:
        raise FormatError(message)

def parse(data):
    """Return records with zero-copy payload views; never scan for guessed boundaries."""
    view = memoryview(data)
    pos = 0
    records = []
    while pos < len(data):
        check(len(records) < MAX_RECORDS, 'record count exceeds safety limit')
        check(len(data)-pos >= HEADER.size, f'0x{pos:x}: truncated header')
        kind, size, wall, tick, flag = HEADER.unpack_from(data, pos)
        check(kind in (0, 1, 3), f'0x{pos:x}: unknown type {kind}')
        check(flag == 0xffffffff, f'0x{pos:x}: unexpected final field {flag:#x}')
        check(0 < size <= MAX_RECORD, f'0x{pos:x}: invalid payload size {size}')
        end = pos + HEADER.size + size
        check(end <= len(data), f'0x{pos:x}: truncated payload, need {size} bytes')
        payload = view[pos+HEADER.size:end]
        if kind == 3:
            check(size == 1280, f'0x{pos:x}: unsupported audio size {size}')
        else:
            check(payload[:4] == START, f'0x{pos:x}: no expected Annex B start code')
        records.append((pos, kind, size, wall, tick, flag, payload))
        pos = end
    check(records and records[0][1] == 1, 'expected initial video keyframe record')
    return records

def clock_series(records):
    # Unwrap each stream independently, then align the first audio tick with video.
    # A single interval must be positive and <=10 s; refuse ambiguous resets.
    result = [records[0][4]] if records else []
    for prev, cur in zip(records, records[1:]):
        delta = (cur[4] - prev[4]) & 0xffffffff
        check(0 < delta <= 10*CLOCK, f'0x{cur[0]:x}: ambiguous clock jump {delta}')
        result.append(result[-1]+delta)
    return result

def signed_delta(a,b):
    return ((a-b+2**31) % 2**32)-2**31

def rbsp(nal):
    # Remove emulation-prevention bytes only after two zero bytes.
    out = bytearray(); zeros = 0
    for b in nal[1:]:
        if zeros >= 2 and b == 3:
            zeros = 0
            continue
        out.append(b); zeros = zeros+1 if b == 0 else 0
    return bytes(out)

class Bits:
    def __init__(self, data): self.data = data; self.pos = 0
    def read(self,n):
        check(0 <= n <= 32 and self.pos+n <= len(self.data)*8, 'truncated H.264 syntax')
        value = 0
        for _ in range(n):
            value = (value<<1) | ((self.data[self.pos//8]>>(7-self.pos%8))&1)
            self.pos += 1
        return value
    def ue(self):
        n = 0
        while not self.read(1):
            n += 1; check(n <= 31,'oversized Exp-Golomb code')
        return (1<<n)-1+self.read(n)
    def se(self):
        x = self.ue(); return (x+1)//2 if x&1 else -(x//2)

def sps_info(nal):
    """Narrow SPS parser: observed Main profile, 4:2:0, progressive, POC type 2."""
    b = Bits(rbsp(nal)); profile = b.read(8); b.read(8); b.read(8)
    check(profile == 77, 'unsupported AVC profile (expected Main)')
    sps_id=b.ue(); check(b.ue() <= 12,'invalid frame_num width')
    check(b.ue() == 2, 'unsupported picture order count mode')
    b.ue(); b.read(1)
    width=(b.ue()+1)*16; height=(b.ue()+1)*16
    check(b.read(1)==1,'interlaced AVC not supported'); b.read(1)
    if b.read(1):
        left,right,top,bottom = (b.ue() for _ in range(4))
        width-=2*(left+right); height-=2*(top+bottom)
    check(0 < width <= 8192 and 0 < height <= 8192,'invalid AVC dimensions')
    check(b.read(1)==1,'SPS lacks VUI timing')
    if b.read(1):
        if b.read(8)==255: b.read(16); b.read(16)
    if b.read(1): b.read(1)
    if b.read(1):
        b.read(3); b.read(1)
        if b.read(1): b.read(8); b.read(8); b.read(8)
    if b.read(1): b.ue(); b.ue()
    check(b.read(1)==1,'SPS lacks timing_info')
    units,scale,fixed=b.read(32),b.read(32),b.read(1)
    check(units and scale and fixed,'unsupported nonfixed or zero SPS timing')
    terminal = (2*units*CLOCK + scale//2)//scale
    check(0 < terminal <= CLOCK,'invalid nominal frame duration')
    return width,height,sps_id,units,scale,terminal

def split_nals(payload):
    # The observed format uses four-byte Annex B delimiters exclusively.
    parts = bytes(payload).split(START)
    check(parts[0]==b'' and all(parts[1:]),'invalid Annex B delimiters')
    for nal in parts[1:]:
        check(not nal[0]&0x80 and b'\x00\x00\x01' not in nal,'invalid/unsupported NAL framing')
    return parts[1:]

def video_samples(video):
    configs=[]; samples=[]; ids=[]; sync=[]; info=None; active=None
    for index,r in enumerate(video,1):
        nals=split_nals(r[6]); kinds=[n[0]&31 for n in nals]
        expected=[7,8,5] if r[1]==1 else [1]
        check(kinds==expected,f'0x{r[0]:x}: unexpected NAL types {kinds}')
        if r[1]==1:
            sps,pps=nals[:2]; new=sps_info(sps)
            pb=Bits(rbsp(pps)); pps_id=pb.ue(); check(pb.ue()==new[2],'PPS/SPS ID mismatch')
            if info: check(new[:2]==info[:2],'resolution changes not supported')
            info=new; pair=(sps,pps)
            if pair not in configs: configs.append(pair)
            active=configs.index(pair)+1; sync.append(index)
        slice_nal=nals[-1]; sb=Bits(rbsp(slice_nal))
        first=sb.ue(); typ=sb.ue(); sid=sb.ue()
        check(first==0 and typ%5 in ((2,) if r[1]==1 else (0,)) and sid==pps_id,
              f'0x{r[0]:x}: unsupported slice layout/type/PPS')
        samples.append(u32(len(slice_nal))+slice_nal); ids.append(active)
    return configs,samples,ids,sync,info

# ISO BMFF / QuickTime writing. All offsets are absolute, 32-bit, and bounded.
def u16(*n): return struct.pack('>'+ 'H'*len(n),*n)
def u32(*n): return struct.pack('>'+ 'I'*len(n),*n)
def box(tag,*parts):
    size=8+sum(map(len,parts)); check(size < 2**32,'box too large')
    return u32(size)+tag+b''.join(parts)
def full(tag,version,flags,*parts):
    return box(tag,bytes([version])+flags.to_bytes(3,'big'),*parts)
MATRIX=u32(0x10000,0,0,0,0x10000,0,0,0,0x40000000)

def runs(items):
    out=[]
    for item in items:
        if out and out[-1][1]==item: out[-1]=(out[-1][0]+1,item)
        else: out.append((1,item))
    return out

def avc_entry(sps,pps,w,h):
    check(len(sps)<65536 and len(pps)<65536,'parameter set too large')
    avcc=box(b'avcC',bytes([1,sps[1],sps[2],sps[3],255,225]),u16(len(sps)),sps,b'\x01',u16(len(pps)),pps)
    visual=(b'\0'*6+u16(1)+b'\0'*16+u16(w,h)+u32(0x480000,0x480000,0)+u16(1)+b'\0'*32+u16(24,65535))
    return box(b'avc1',visual,avcc)

def video_track(track_id,entries,durations,sizes,offsets,desc,sync,scale,media_duration,movie_duration,delay,w,h):
    # One video sample per chunk; sample descriptions change at SPS/PPS changes.
    stsd=full(b'stsd',0,0,u32(len(entries)),*entries)
    times=runs(durations); stts=full(b'stts',0,0,u32(len(times)),*(u32(n,d) for n,d in times))
    changes=[(i+1,1,v) for i,v in enumerate(desc) if i==0 or v!=desc[i-1]]
    stsc=full(b'stsc',0,0,u32(len(changes)),*(u32(*x) for x in changes))
    stsz=full(b'stsz',0,0,u32(0,len(sizes)),*(u32(x) for x in sizes))
    stco=full(b'stco',0,0,u32(len(offsets)),*(u32(x) for x in offsets))
    stss=full(b'stss',0,0,u32(len(sync)),*(u32(x) for x in sync))
    stbl=box(b'stbl',stsd,stts,stsc,stsz,stco,stss)
    dinf=box(b'dinf',full(b'dref',0,0,u32(1),full(b'url ',0,1)))
    minf=box(b'minf',full(b'vmhd',0,1,u16(0,0,0,0)),dinf,stbl)
    mdhd=full(b'mdhd',0,0,u32(0,0,scale,media_duration),u16(0x55c4,0))
    hdlr=full(b'hdlr',0,0,u32(0),b'vide',b'\0'*12,b'Video\0')
    mdia=box(b'mdia',mdhd,hdlr,minf)
    tkhd=full(b'tkhd',0,7,u32(0,0,track_id,0,movie_duration+delay),b'\0'*8,u16(0,0,0,0),MATRIX,u32(w<<16,h<<16))
    edts=b''
    if delay:
        edts=box(b'edts',full(b'elst',0,0,u32(2),u32(delay,0xffffffff,0x10000),u32(movie_duration,0,0x10000)))
    return box(b'trak',tkhd,edts,mdia)

def make_movie(path,configs,samples,desc,sync,info,vt,pcm=b'',audio_offset=0,quicktime=False):
    """MP4 video, or MP4/MOV video + contiguous PCM with initial offset.
    Video deltas use the actual 32-bit source clock; final hold comes from SPS.
    PCM uses inferred 8 kHz sample clock, not jittery packet arrival times.
    """
    w,h,_,_,_,terminal=info
    durations=[b-a for a,b in zip(vt,vt[1:])]+[terminal]
    vdur=sum(durations); check(vdur<2**32,'movie exceeds v0 duration limit')
    combined=bool(pcm)
    if quicktime: ftyp=box(b'ftyp',b'qt  ',u32(0),b'qt  ')
    elif combined: ftyp=box(b'ftyp',b'iso8',u32(0),b'iso8isomavc1')
    else: ftyp=box(b'ftyp',b'isom',u32(0x200),b'isomiso2avc1mp41')
    pos=len(ftyp)+8; offsets=[]; sizes=[]
    for sample in samples:
        offsets.append(pos); sizes.append(len(sample)); pos+=len(sample)
    aoff=pos; pos+=len(pcm); check(pos<2**32,'media data exceeds 32-bit offsets')
    vdelay=max(0,-audio_offset) if combined else 0
    adelay=max(0,audio_offset) if combined else 0
    tracks=[video_track(1,[avc_entry(s,p,w,h) for s,p in configs],durations,sizes,offsets,desc,sync,CLOCK,vdur,vdur,vdelay,w,h)]
    total=vdur+vdelay
    if combined:
        n=len(pcm)//2; adur=n*125  # 1e6 / 8000 exact
        base=b'\0'*6+u16(1)+b'\0'*8+u16(1,16,0,0)+u32(AUDIO_RATE<<16)
        # ISO PCM integer sample entry: format flag 1 = little endian, 16 bits.
        entry=box(b'sowt',base) if quicktime else box(b'ipcm',base,full(b'pcmC',0,0,b'\x01\x10'))
        # One sample-table run covers all contiguous PCM samples.
        tracks.append(audio_track(entry,n,aoff,adur,adelay))
        total=max(total,adur+adelay)
    check(total<2**32,'movie exceeds v0 duration limit')
    mvhd=full(b'mvhd',0,0,u32(0,0,CLOCK,total,0x10000),u16(0x100,0),b'\0'*8,MATRIX,b'\0'*24,u32(len(tracks)+1))
    moov=box(b'moov',mvhd,*tracks)
    with path.open('xb') as f:
        f.write(ftyp); f.write(u32(pos-len(ftyp))+b'mdat')
        for sample in samples: f.write(sample)
        f.write(pcm); f.write(moov)
    return vdur

def audio_track(entry,n,offset,duration,delay):
    stbl=box(b'stbl',full(b'stsd',0,0,u32(1),entry),full(b'stts',0,0,u32(1,n,1)),
        full(b'stsc',0,0,u32(1,1,n,1)),full(b'stsz',0,0,u32(2,n)),full(b'stco',0,0,u32(1,offset)))
    dinf=box(b'dinf',full(b'dref',0,0,u32(1),full(b'url ',0,1)))
    minf=box(b'minf',full(b'smhd',0,0,u16(0,0)),dinf,stbl)
    mdia=box(b'mdia',full(b'mdhd',0,0,u32(0,0,AUDIO_RATE,n),u16(0x55c4,0)),
        full(b'hdlr',0,0,u32(0),b'soun',b'\0'*12,b'Sound\0'),minf)
    tkhd=full(b'tkhd',0,7,u32(0,0,2,0,duration+delay),b'\0'*8,u16(0,0,0x100,0),MATRIX,u32(0,0))
    edts=box(b'edts',full(b'elst',0,0,u32(2),u32(delay,0xffffffff,0x10000),u32(duration,0,0x10000))) if delay else b''
    return box(b'trak',tkhd,edts,mdia)

def wall_iso(ms):
    try:
        from datetime import timedelta
        return (datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=ms)).isoformat(timespec='milliseconds')
    except (OverflowError,ValueError): return ''

def write_json(path,object_):
    with path.open('x',encoding='utf-8') as f: json.dump(object_,f,indent=2); f.write('\n')

def extract(source,root,elementary_only=False,pcm_only=False):
    with source.open('rb') as f: data=f.read(MAX_FILE+1)
    check(len(data)<=MAX_FILE,'source exceeds 256 MiB safety limit')
    digest=hashlib.sha256(data).hexdigest(); records=parse(data)
    video=[r for r in records if r[1] in (0,1)]; audio=[r for r in records if r[1]==3]
    clock_error=None
    try:
        vt=clock_series(video); at=clock_series(audio)
        offset=signed_delta(audio[0][4],video[0][4]) if audio else 0
        if audio: at=[t-at[0]+vt[0]+offset for t in at]
    except FormatError as e:
        if not elementary_only: raise
        vt=[]; at=[]; offset=None; clock_error=str(e)
    if elementary_only:
        # Check the observed stream type layout without imposing SPS timing or slice rules.
        for r in video:
            kinds=[n[0]&31 for n in split_nals(r[6])]
            check(kinds==([7,8,5] if r[1]==1 else [1]),f'0x{r[0]:x}: unsupported NAL layout {kinds}')
    # Refuse mux if clock scale is not supported by independent wall-clock span.
    for rr,tt in [(video,vt),(audio,at)]:
        if len(rr)>1 and not elementary_only:
            span=tt[-1]-tt[0]; wall=(rr[-1][3]-rr[0][3])*1000
            check(abs(span-wall)<=max(CLOCK,span//10),'source clocks disagree; use --elementary-only')
    if audio and not elementary_only:
        check(abs(offset)<=10*CLOCK,'audio start offset ambiguous')
        if len(at)>1:
            expected=(len(at)-1)*80_000
            check(abs(at[-1]-at[0]-expected)<=max(80_000,expected//100),'audio clock does not support 8 kHz PCM; use --elementary-only')
    configs,samples,desc,sync,info=video_samples(video) if not elementary_only else ([],[],[],[],None)
    pcm=b''.join(r[6] for r in audio)
    dest=root/source.stem
    dest.mkdir(exist_ok=False)  # existing outputs are never replaced
    with (dest/'video.h264').open('xb') as f:
        for r in video: f.write(r[6])
    if audio:
        with (dest/'audio.pcm').open('xb') as f: f.write(pcm)
        if not elementary_only:
            with (dest/'audio.wav').open('xb') as raw:
                with wave.open(raw,'wb') as f:
                    f.setnchannels(1); f.setsampwidth(2); f.setframerate(AUDIO_RATE); f.writeframes(pcm)
    times={r[0]:t-vt[0] for rr,tt in [(video,vt),(audio,at)] for r,t in zip(rr,tt)}
    with (dest/'records.csv').open('x',newline='',encoding='utf-8') as f:
        writer=csv.writer(f);writer.writerow(['header_offset','payload_offset','type','payload_bytes','epoch_ms_raw','epoch_ms_as_utc','counter_u32_raw','counter_relative_to_first_video_us_inferred','final_u32_hex'])
        for pos,kind,size,wall,tick,flag,_ in records:
            writer.writerow([pos,pos+24,kind,size,wall,wall_iso(wall),tick,times.get(pos,''),f'{flag:08x}'])
    meta={'source':source.name,'source_bytes':len(data),'source_sha256':digest,'records':len(records),
          'types':dict(Counter(r[1] for r in records)),'video_frames':len(video),'audio_records':len(audio),
          'video_first_wall_utc':wall_iso(video[0][3]),'video_last_wall_utc':wall_iso(video[-1][3]),
          'video_first_to_last_us_inferred':vt[-1]-vt[0] if vt else None, 'audio_first_relative_to_video_us_inferred':offset if audio else None,
          'audio_pcm_bytes':len(pcm),'audio_clock_rate_inferred':AUDIO_RATE if audio and not elementary_only else None,
          'elementary_only':elementary_only,'clock_error':clock_error}
    if not elementary_only:
        meta['dimensions']=list(info[:2]);meta['sps_timing']=[list(sps_info(s)[3:]) for s,p in configs]
        meta['terminal_frame_hold_us_from_last_sps']=info[-1]
        meta['mp4_video_duration_us']=make_movie(dest/'video.mp4',configs,samples,desc,sync,info,vt)
        if audio:
            make_movie(dest/'with_audio_pcm.mp4',configs,samples,desc,sync,info,vt,pcm,offset)
            make_movie(dest/'with_audio.mov',configs,samples,desc,sync,info,vt,pcm,offset,quicktime=True)
            meta['audio_pcm_duration_us']=len(pcm)//2*125
            if os.name=='nt' and not pcm_only:
                try:
                    from windows_aac import create_compatible_mp4
                    meta['aac_playback_copy']=create_compatible_mp4(
                        dest/'with_audio_pcm.mp4',dest/'audio.wav',dest/'with_audio.mp4',
                        offset,meta['mp4_video_duration_us'])
                except (OSError,ValueError,struct.error,ImportError) as exc:
                    meta['aac_error']=str(exc)
            else:
                meta['aac_skipped']='PCM-only requested' if pcm_only else 'Windows native encoder unavailable on this OS'
            meta['audio_last_packet_drift_us']=at[-1]-at[0]-(len(at)-1)*80000
            meta['combined_audio_timing']='Initial counter offset, then contiguous inferred 8000 Hz PCM; raw packet timing retained in CSV.'
    meta['output_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(dest.iterdir()) if p.is_file()}
    write_json(dest/'manifest.json',meta) # presence indicates successful completion
    return meta

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path,help='one .media file or directory (nonrecursive)')
    p.add_argument('--output',required=True,type=Path,help='separate output directory; new subfolder per input')
    p.add_argument('--elementary-only',action='store_true',help='raw video/audio plus records; skip movie and WAV assumptions')
    p.add_argument('--pcm-only',action='store_true',help='skip native Windows AAC encoding; keep lossless PCM outputs')
    args=p.parse_args(argv)
    try:
        src=args.input.resolve(strict=True); root=args.output.resolve()
        if src.is_dir():
            sources=sorted(x for x in src.iterdir() if x.is_file() and x.suffix.lower()=='.media')
        else: sources=[src] if src.suffix.lower()=='.media' else []
        check(sources,'no .media inputs found')
        check(root != (src if src.is_dir() else src.parent),'output must be separate from input directory')
        root.mkdir(parents=True,exist_ok=True)
    except (OSError,ValueError) as e:
        print(f'ERROR: {e}',file=sys.stderr);return 2
    failures=0
    for source in sources:
        try:
            m=extract(source,root,args.elementary_only,args.pcm_only)
            if m.get("aac_error"):
                failures+=1; print(f"ERROR {source.name}: AAC playback copy failed; lossless outputs retained: {m['aac_error']}",file=sys.stderr)
                continue
            print(f"OK {source.name}: {m['video_frames']} video frames, {m['audio_records']} audio records; SHA256 {m['source_sha256']}")
        except (OSError,ValueError,struct.error,OverflowError) as e:
            failures+=1; print(f'ERROR {source.name}: {e}; no existing outputs overwritten. A folder without manifest.json is incomplete.',file=sys.stderr)
    return 1 if failures else 0

if __name__=='__main__': sys.exit(main())
