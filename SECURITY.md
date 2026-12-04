# Security

Treat camera files as untrusted binary input. The extractor rejects unsupported record layouts and limits input size, record size, and record count. No network access or third-party Python packages are required. On Windows, AAC playback copies use the installed Windows PowerShell executable with a fixed local script and file paths passed through environment variables, not interpolated into commands. The --pcm-only and --elementary-only modes skip this subprocess. Original recordings are read-only; outputs use exclusive creation. This alpha has not undergone a comprehensive security audit or fuzz campaign.

Please report suspected vulnerabilities privately to the repository maintainer. Do not attach private recordings, credentials, or personal information to a public issue.
