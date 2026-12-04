# Security

Treat camera files as untrusted binary input. The extractor rejects unsupported record layouts and limits input size, record size, and record count. It does not use network access, external processes, or third-party Python libraries. The initial alpha has not undergone a comprehensive security audit or fuzz campaign.

Please report suspected vulnerabilities privately to the repository maintainer; do not attach private recordings, credentials, or personal information to a public issue. A public reporting address will be selected when the repository is created.
