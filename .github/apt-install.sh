#!/usr/bin/env bash
# apt-install.sh <package>...: install packages from the Ubuntu sources only.
# A plain `apt-get update` also reads the runner's third-party lists, and one of
# them answering 403, as packages.microsoft.com has, fails the job.
set -euo pipefail

sources="${APT_UBUNTU_SOURCES:-/etc/apt/sources.list.d/ubuntu.sources}"
[ -f "$sources" ] || { echo "apt-install: no Ubuntu sources at $sources" >&2; exit 1; }

sudo apt-get update -o Dir::Etc::sourcelist="$sources" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0
sudo apt-get install -y "$@"
