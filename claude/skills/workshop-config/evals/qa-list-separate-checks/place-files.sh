#!/usr/bin/env bash
set -eu
# Builds the repo this case starts from, in the current directory.
git init -q --bare -b main remotes/web-shop.git
git init -q -b main repos/web-shop
printf '{"scripts": {"lint": "eslint .", "typecheck": "tsc --noEmit", "test": "vitest run"}}\n' > repos/web-shop/package.json
git -C repos/web-shop -c user.name=t -c user.email=t@x add -A
git -C repos/web-shop -c user.name=t -c user.email=t@x commit -qm init
git -C repos/web-shop remote add origin "$PWD/remotes/web-shop.git"
git -C repos/web-shop push -q origin main
git -C repos/web-shop remote set-head origin main
mkdir -p config
