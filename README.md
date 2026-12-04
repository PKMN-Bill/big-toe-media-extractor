# Big Toe Media Extractor v0.1.1

*Stubbornly committed to your data belonging to you.*

Independent offline extraction for the observed Smart Life/Tuya camera .media container variant. Alpha software.

## Requirements

Python 3.9+. No third-party Python packages, third-party media utilities, or internet connection required. On Windows the default AAC playback copy uses Windows PowerShell and the built-in Windows media encoder. Keep media_extract.py and windows_aac.py together.

## Usage

    py -3 media_extract.py "D:\Camera\Originals" --output "D:\Camera\Extracted"

Pass a single .media file or directory (nonrecursive). On Linux, use python3 instead; the native AAC feature is Windows-only.

## Outputs

- with_audio.mp4: Windows AAC-LC playback copy (original H.264, audio resampled to 48 kHz mono, target 96 kbps).
- with_audio.mov: original H.264 and lossless PCM.
- with_audio_pcm.mp4: original PCM-in-MP4 preservation copy; some players reject this audio format.
- video.mp4: video only.
- audio.wav, audio.pcm, video.h264: original samples and elementary streams.
- records.csv and manifest.json: extraction metadata and SHA-256 integrity hashes.

Add --pcm-only for lossless extraction without a Windows PowerShell subprocess, or --elementary-only for elementary streams without muxing. Input files are read-only. Existing output subfolders are refused. A folder without manifest.json is incomplete. AAC failure is reported in the manifest and CLI; lossless outputs remain available. Other operating systems do not produce the AAC playback copy.

## Validation

Windows 11 Home, Python 3.13: all five private samples (630 video frames, 724 audio records) converted successfully. Windows decoded AAC from all five MP4s. Original input hashes, encoded video tracks, and lossless output hashes matched the previous extraction. Six synthetic public and eight private regression tests passed. PCM-only mode tested. Full visual and audible playback in Windows Media Player of the new AAC files remains to be confirmed.

Run public tests without private recordings:

    py -3 -m unittest -v

## Limitations

Only the observed 24-byte little-endian container variant, H.264 Main profile with observed slice layout, and inferred 8 kHz mono 16-bit PCM are supported. Input files limited to 256 MiB. Initial audio/video offset is preserved in muxing; AAC encoder priming is not compensated, and AAC audio is lossy. MOV and raw PCM are preservation outputs. Unknown layouts are rejected. Other camera models/firmware remain untested. AAC requires functioning Windows media components.

Not affiliated with Smart Life or Tuya. Use only recordings you are authorized to access.
