#!/usr/bin/env bats
# .github/ci-part.sh, which splits the suites for ci.yml, and the job that needs every part.

load helpers

setup() {
  CI="$REPO_ROOT/.github/workflows/ci.yml"
  REPO="$BATS_TEST_TMPDIR/repo"
  mkdir -p "$REPO/.github" "$REPO/tests" "$REPO/plugins/workshop/tests/deep"
  cp "$REPO_ROOT/.github/ci-part.sh" "$REPO/.github/"
  for file in tests/{a,b,c}.bats plugins/workshop/tests/{test_a.py,test_b.py,fakes.py,deep/c_test.py}; do echo x >"$REPO/$file"; done
  git -C "$REPO" init -q
  git -C "$REPO" add .
}

@test "the parts hold each test file once, in folders below too, and no helper" {
  for part in 0 1; do "$REPO/.github/ci-part.sh" workshop "$part" 2; done >"$BATS_TEST_TMPDIR/held"
  run sort "$BATS_TEST_TMPDIR/held"
  [ "$output" = "$(printf 'plugins/workshop/tests/%s\n' deep/c_test.py test_a.py test_b.py)" ]
  run "$REPO/.github/ci-part.sh" workshop check 2
  [ "$status" -eq 0 ]
}

@test "the check fails and names a tracked file that no part holds" {
  rm "$REPO/tests/b.bats"
  run "$REPO/.github/ci-part.sh" bats check 2
  [ "$status" -eq 1 ]
  [[ "$output" == *"< tests/b.bats"* ]]
}

@test "an empty part fails, as pytest without a file would run them all" {
  run "$REPO/.github/ci-part.sh" bats 3 4
  [ "$status" -ne 0 ]
  [[ "$output" == *"part 3 of 4 is empty"* ]]
}

@test "the test job needs every other job and passes only when each one succeeded" {
  jobs="$(sed -n '/^jobs:/,$s/^  \([a-z-]*\):$/\1/p' "$CI" | grep -vx test | paste -sd, | sed 's/,/, /g')"
  [ -n "$jobs" ]
  test_job="$(sed -n '/^  test:$/,$p' "$CI")"
  [[ "$test_job" == *"    needs: [$jobs]"* ]]
  [[ "$test_job" == *"    if: always()"* ]]

  guard="$(sed -n '/^        run: |$/,$s/^          //p' <<<"$test_job")"
  [ -n "$guard" ]
  RESULTS="success success success" run bash -e -c "$guard"
  [ "$status" -eq 0 ]
  for bad in "success failure success" "success success skipped" "cancelled success success" "success success" ""; do
    RESULTS="$bad" run bash -e -c "$guard"
    [ "$status" -ne 0 ]
  done
}
