# Failing CI on #12

- `upload-report`: the upload step got `401 Unauthorized: token expired on 2026-12-01` for `REPORT_TOKEN`. Kind: outside the code. I changed nothing.

## Needs you

- Make a new token on the report server and save it as the `REPORT_TOKEN` repository secret.

## Handover

- Nothing in the change causes the failure, so there is no commit.

VERDICT: NEEDS_YOU
