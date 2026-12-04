# Changelog

## v0.1.1 - Windows Audio Compatibility Update

- Windows MP4 playback copies now use H.264 and AAC-LC through built-in Windows media encoding.
- Preserve the original video and retain PCM-in-MP4 as with_audio_pcm.mp4.
- Preserve lossless MOV, WAV and raw elementary streams.
- Preserve initial audio/video offset; AAC encoder priming is not compensated.
- Add --pcm-only to skip native encoding and retain the no-external-process workflow.
- Non-Windows platforms continue producing lossless outputs.
- Explicitly report AAC failures while retaining lossless files.
- Five samples successfully converted and AAC decoded using native Windows components. Six public and eight private regression tests passed.
- No third-party media software or network required.

## v0.1.0 - Initial alpha

- Original bounded parser for observed 24-byte record layout.
- Offline H.264 and PCM recovery; Python MP4/MOV multiplexing.
- Read-only source access, exclusive output creation, and SHA-256 manifests.
- Nonrecursive batch extraction and elementary-stream mode.
- Five-sample Linux validation and Windows 11 Home extraction tests.

## Planned

- Streaming record processing and reduced peak memory use.
- Recursive batch processing with preserved directory structure.
- Additional malformed-input and fuzz tests.
- More camera/firmware compatibility tests and native playback checks.
