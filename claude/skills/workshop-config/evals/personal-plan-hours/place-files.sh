#!/usr/bin/env bash
set -eu
# Builds the repo this case starts from, in the current directory.
git init -q --bare -b main remotes/side-project.git
git init -q -b main repos/side-project
printf '{"scripts": {"test": "node --test"}}\n' > repos/side-project/package.json
git -C repos/side-project -c user.name=t -c user.email=t@x add -A
git -C repos/side-project -c user.name=t -c user.email=t@x commit -qm init
git -C repos/side-project remote add origin "$PWD/remotes/side-project.git"
git -C repos/side-project push -q origin main
git -C repos/side-project remote set-head origin main
mkdir -p config
