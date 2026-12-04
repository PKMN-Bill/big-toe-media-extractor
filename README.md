# Big Toe Media Extractor v0.1.0

*Stubbornly committed to your data belonging to you.*

An independent, offline Python extractor for the observed Smart Life/Tuya camera .media container variant. This is the initial alpha release.

## Requirements

Python 3.9 or newer. The extractor uses only the standard library, requires no network access, and does not invoke external programs. Tested on Linux and Windows 11 Home (Python 3.13 on Windows).

## Usage

    py -3 media_extract.py "D:\Camera\Originals" --output "D:\Camera\Extracted"

Pass a single .media file or a directory of .media files (nonrecursive). On Linux, use python3 instead of py -3. To extract elementary streams without muxing or interpreting audio parameters, add --elementary-only.

Outputs: H.264 video, raw PCM audio, CSV record metadata, SHA-256 manifest, video-only MP4, and when audio is present, WAV, MP4 with PCM and MOV with PCM. Existing output subfolders are refused. A folder without manifest.json is incomplete.

## Validation

Five private samples: 630 video frames, 724 audio records, all source bytes accounted for. Eight original regression tests passed on Windows. All five original source hashes remained unchanged. All 15 MP4/MOV variants opened with the Windows media API; full native Windows playback and audio verification remain untested. Earlier Linux independent decoding verified the recovered streams. Private samples and their identifying metadata are not distributed.

The included synthetic tests can be run without private recordings:

    py -3 -m unittest -v test_public

## Limitations

Only the observed 24-byte little-endian container variant, H.264 Main profile with the observed slice layout, and inferred 8 kHz mono 16-bit PCM are supported. Inputs are limited to 256 MiB per file. PCM inside MP4 has limited player compatibility; try MOV or separate video/WAV. Frame timing uses the inferred microsecond counter; the final frame hold uses the SPS nominal interval. Audio uses a contiguous sample clock. Unknown record structures are rejected. Other camera models and firmware are untested.

## Independence

This project is not affiliated with Smart Life or Tuya. No proprietary extractor or third-party extraction code was used. Use only recordings you are authorized to access.
