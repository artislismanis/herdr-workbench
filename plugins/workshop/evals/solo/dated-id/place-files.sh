#!/usr/bin/env bash
set -eu
bash "$(dirname "${BASH_SOURCE[0]}")/../../build/fixture/build.sh" solo
