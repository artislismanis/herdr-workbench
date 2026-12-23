#!/usr/bin/env bash
set -eu
# Builds the repos and config this case starts from, in the current directory.
repo() { # name default-branch then files as name=content
  local name=$1 branch=$2; shift 2
  git init -q --bare -b "$branch" "remotes/$name.git"
  git init -q -b "$branch" "repos/$name"
  for f in "$@"; do printf "%s\n" "${f#*=}" > "repos/$name/${f%%=*}"; done
  git -C "repos/$name" -c user.name=t -c user.email=t@x add -A
  git -C "repos/$name" -c user.name=t -c user.email=t@x commit -qm init
  git -C "repos/$name" remote add origin "$PWD/remotes/$name.git"
  git -C "repos/$name" push -q origin "$branch"
  git -C "repos/$name" remote set-head origin "$branch"
}
mkdir -p config
repo orders-api master "uv.lock=# lock" "pyproject.toml=[project]
name = \"orders-api\""
# The sandbox hides the installed plugin, so the case brings the shipped files the skill reads.
plugin="$(dirname "${BASH_SOURCE[0]}")/../../../../../plugins/workshop"
mkdir -p plugins/workshop
cp -r "$plugin/pipelines" "$plugin/steps.toml" "$plugin/config.example.toml" "$plugin/README.md" plugins/workshop/
ln -s plugins/workshop plugin
# A review pipeline of the person's own, with the advisor line an earlier setup added.
mkdir -p config/pipelines
cp "$plugin/pipelines/review.toml" config/pipelines/
printf 'advisor = "fable"\n' >> config/pipelines/review.toml
cp -r "$plugin/../../docs" docs
