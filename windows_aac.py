"""Windows native AAC playback-copy support; no third-party encoder."""
import base64
import os
from pathlib import Path
import struct
import subprocess
import tempfile

MAX_FILE = 512 * 1024 * 1024
_PS = r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFolder,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.CreationCollisionOption,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Transcoding.MediaTranscoder,Windows.Media.Transcoding,ContentType=WindowsRuntime]
$null=[Windows.Media.Transcoding.PrepareTranscodeResult,Windows.Media.Transcoding,ContentType=WindowsRuntime]
$null=[Windows.Media.MediaProperties.MediaEncodingProfile,Windows.Media.MediaProperties,ContentType=WindowsRuntime]
$null=[Windows.Media.MediaProperties.AudioEncodingQuality,Windows.Media.MediaProperties,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'} | Select-Object -First 1
function Await($operation,$type){$task=$asTask.MakeGenericMethod($type).Invoke($null,@($operation));$task.GetAwaiter().GetResult()}
$f=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:BIGTOE_INPUT_WAV)) ([Windows.Storage.StorageFile])
$folder=Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync($env:BIGTOE_TEMP_DIR)) ([Windows.Storage.StorageFolder])
$out=Await ($folder.CreateFileAsync('audio.m4a',[Windows.Storage.CreationCollisionOption]::FailIfExists)) ([Windows.Storage.StorageFile])
$profile=[Windows.Media.MediaProperties.MediaEncodingProfile]::CreateM4a([Windows.Media.MediaProperties.AudioEncodingQuality]::High)
$profile.Audio.ChannelCount=1
$profile.Audio.SampleRate=48000
$profile.Audio.Bitrate=96000
$t=New-Object Windows.Media.Transcoding.MediaTranscoder
$p=Await ($t.PrepareFileTranscodeAsync($f,$out,$profile)) ([Windows.Media.Transcoding.PrepareTranscodeResult])
if(!$p.CanTranscode){throw "AAC encoder unavailable: $($p.FailureReason)"}
$progressTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncActionWithProgress' + [char]96 + '1'} | Select-Object -First 1
$task=$progressTask.MakeGenericMethod([double]).Invoke($null,@($p.TranscodeAsync()))
$task.GetAwaiter().GetResult() | Out-Null
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_bounded(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    require(len(data) <= MAX_FILE, "AAC mux input too large")
    return data


def boxes(data):
    pos = 0
    while pos < len(data):
        require(len(data)-pos >= 8, "truncated MP4 box")
        n, kind = struct.unpack_from(">I4s", data, pos)
        require(8 <= n <= len(data)-pos, "unsupported or invalid MP4 box")
        yield kind, data[pos+8:pos+n], pos
        pos += n


def find(data, kind):
    found = [(b, p) for t, b, p in boxes(data) if t == kind]
    require(len(found) == 1, "missing or duplicate box: " + repr(kind))
    return found[0]


def box(kind, payload):
    require(len(payload) + 8 < 2**32, "MP4 box exceeds 32-bit size")
    return struct.pack(">I4s", len(payload)+8, kind) + payload


def patch32(data, pos, val):
    require(0 <= val < 2**32 and pos+4 <= len(data), "MP4 field out of range")
    return data[:pos]+struct.pack(">I", val)+data[pos+4:]


def rewrite(data, path, fn):
    find(data, path[0])
    return b"".join(box(t, (fn(b) if len(path)==1 else rewrite(b,path[1:],fn))
                        if t==path[0] else b) for t,b,p in boxes(data))


def track(moov, kind):
    found = [b for t,b,p in boxes(moov) if t==b"trak" and
             find(find(b,b"mdia")[0],b"hdlr")[0][8:12]==kind]
    require(len(found)==1, "expected exactly one requested track")
    return found[0]


def table(t, kind):
    return find(find(find(find(t,b"mdia")[0],b"minf")[0],b"stbl")[0],kind)[0]


def chunk(t):
    data=table(t,b"stco")
    require(len(data)==12 and data[:8]==b"\0\0\0\0\0\0\0\1", "expected one audio chunk")
    return struct.unpack_from(">I",data,8)[0]


def mux(pcm_movie, aac_movie, output, offset, video_duration):
    """Mux native AAC into the existing video movie without re-encoding video."""
    v=read_bounded(pcm_movie)
    a=read_bounded(aac_movie)
    vmoov=find(v,b"moov")[0]
    amoov=find(a,b"moov")[0]
    vt=track(vmoov,b"vide")
    oldat=track(vmoov,b"soun")
    at=track(amoov,b"soun")
    oldoff=chunk(oldat)
    aoff=chunk(at)
    adata,apos=find(a,b"mdat")
    vdata,vpos=find(v,b"mdat")
    require(vpos+8<oldoff<=vpos+8+len(vdata), "invalid original video range")
    video=vdata[:oldoff-vpos-8]
    stsz=table(at,b"stsz")
    require(len(stsz)>=12 and stsz[:8]==bytes(8), "unexpected AAC sample sizes")
    count=struct.unpack_from(">I",stsz,8)[0]
    require(0<count<=1000000 and len(stsz)==12+4*count, "invalid AAC sample count")
    size=sum(x[0] for x in struct.iter_unpack(">I",stsz[12:]))
    require(apos+8<=aoff and aoff+size<=apos+8+len(adata), "invalid AAC payload range")
    adata=a[aoff:aoff+size]
    stsc=table(at,b"stsc")
    require(stsc==struct.pack(">5I",0,1,1,count,1), "unsupported AAC chunk layout")
    stts=table(at,b"stts")
    require(stts==struct.pack(">4I",0,1,count,1024), "unsupported AAC frame timing")
    stsd=table(at,b"stsd")
    require(len(stsd)>=16 and stsd[:8]==struct.pack(">2I",0,1) and stsd[12:16]==b"mp4a", "not an AAC track")
    mdia=find(at,b"mdia")[0]
    mdhd=find(mdia,b"mdhd")[0]
    require(len(mdhd)>=24 and mdhd[:4]==bytes(4), "unsupported AAC media header")
    scale,dur=struct.unpack_from(">II",mdhd,12)
    require(scale==48000 and abs(dur-count*1024)<=1024, "unexpected AAC duration or rate")
    require(not any(t==b"edts" for t,b,p in boxes(at)), "unexpected encoder edit list")
    dur=count*1024
    aduration=(dur*1000000+scale//2)//scale
    adelay=max(0,offset)
    vdelay=max(0,-offset)
    mdia=rewrite(mdia,[b"mdhd"],lambda b:patch32(b,16,dur))
    mdia=rewrite(mdia,[b"minf",b"stbl",b"stco"],lambda b:patch32(b,8,oldoff))
    tkhd=find(at,b"tkhd")[0]
    require(len(tkhd)>=24 and tkhd[0]==0 and struct.unpack_from(">I",tkhd,12)[0]==2,"unexpected AAC track header")
    tkhd=patch32(tkhd,20,aduration+adelay)
    edts=b""
    if adelay:
        edts=box(b"edts",box(b"elst",struct.pack(">8I",0,2,adelay,0xffffffff,0x10000,aduration,0,0x10000)))
    at=box(b"tkhd",tkhd)+edts+box(b"mdia",mdia)
    mvhd=find(vmoov,b"mvhd")[0]
    require(len(mvhd)>=20 and mvhd[0]==0 and struct.unpack_from(">I",mvhd,12)[0]==1000000,"unexpected movie clock")
    mvhd=patch32(mvhd,16,max(aduration+adelay,video_duration+vdelay))
    require(len(video)+len(adata)+8<2**32, "combined media too large")
    moov=box(b"moov",box(b"mvhd",mvhd)+box(b"trak",vt)+box(b"trak",at))
    with output.open("xb") as f:
        f.write(v[:vpos])
        f.write(struct.pack(">I4s",len(video)+len(adata)+8,b"mdat"))
        f.write(video)
        f.write(adata)
        f.write(moov)
    return {"codec":"AAC","sample_rate":scale,"channels":1,"target_bitrate":96000,
            "encoded_frames":count,"encoded_duration_us":aduration,
            "encoder_priming_compensated":False}


def create_compatible_mp4(pcm_movie, wav, output, offset, video_duration):
    require(os.name=="nt","Windows AAC encoder requires Windows")
    powershell=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    require(powershell.is_file(),"Windows PowerShell unavailable")
    command=base64.b64encode(_PS.encode("utf-16le")).decode("ascii")
    with tempfile.TemporaryDirectory(prefix="bigtoe-aac-") as tmp:
        env=os.environ.copy()
        env["BIGTOE_INPUT_WAV"]=str(wav.resolve(strict=True))
        env["BIGTOE_TEMP_DIR"]=str(Path(tmp).resolve())
        try:
            result=subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-EncodedCommand",command],
                                  shell=False,env=env,capture_output=True,timeout=180,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Windows AAC encoder timed out") from exc
        require(result.returncode==0,"Windows AAC encoding failed: "+result.stderr.decode(errors="replace")[-2000:])
        return mux(pcm_movie,Path(tmp)/"audio.m4a",output,offset,video_duration)
