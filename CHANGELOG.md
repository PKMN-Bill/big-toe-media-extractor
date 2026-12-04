# Changelog

## v0.1.0 - Initial alpha

- Original 24-byte record parser and bounded input validation.
- Offline H.264 and PCM recovery.
- Python-only MP4/MOV multiplexing with variable video frame timing.
- Read-only source access, exclusive output creation, and SHA-256 manifests.
- Nonrecursive batch extraction and raw elementary-stream mode.
- Five-sample Linux validation and Windows 11 Home extraction tests.

## Planned (not yet implemented)

- Streaming record processing and reduced peak memory usage.
- Recursive batch processing with preserved directory structure.
- Additional malformed-input and fuzz tests.
- More camera/firmware compatibility tests and native playback checks.
