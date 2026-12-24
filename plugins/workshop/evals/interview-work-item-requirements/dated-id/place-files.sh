#!/usr/bin/env bash
set -eu
bash "$(dirname "${BASH_SOURCE[0]}")/../../tasks/fixture/build.sh" interview-work-item-requirements
