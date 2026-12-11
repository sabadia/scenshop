# Security policy

## Reporting a vulnerability
Please report vulnerabilities privately through GitHub's
[private vulnerability reporting](https://github.com/sabadia/scenshop/security/advisories/new)
rather than a public issue. Do not attach real media, transcripts or API keys.

## Scope and data handling
Scenshop processes user-supplied media, which may include sensitive or adult
content. By design:

- transcript/translation text, audio and frames are never written to logs or
  telemetry spans;
- provider API keys are `SecretStr` values, scrubbed from logs and never
  returned by the API;
- the API binds to loopback by default and refuses a non-loopback bind without
  an API key;
- uploaded and generated files live in the data directory and are deleted
  after the configured retention period.
