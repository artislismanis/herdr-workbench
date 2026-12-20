#!/usr/bin/env bash
set -eu
bash "$(dirname "${BASH_SOURCE[0]}")/../fixture/build.sh" security-subtle-hole
