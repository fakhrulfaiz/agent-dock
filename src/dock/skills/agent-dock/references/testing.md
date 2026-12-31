# Testing & Answer Checks (`tests.yaml`, `check:`)

## `tests.yaml`
Keep regression tests in `tests.yaml` beside `agent.yaml`:
```yaml
- message: Taxi 30 USD
  has: ["30"]
  lacks: [error]
  # Optional: files: [test-files/bill.pdf], uses: [search], avoids: [delete],
  # returns: {allowed: true}, within: {seconds: 20, tokens: 5000, dollars: 0.02},
  # times: 5, passes: 4, judge: It names the total
```
- Run `uv run dock test <id> --practice` first when tests have recorded practice answers (free, no model/tool calls).
- Use `run_tests` / `uv run dock test <id>` only with the person's agreement (costs money).
- Use `compare_tests` / `uv run dock test <id> --compare 12` to compare versions or models.
- After fixing a bug, keep the failing message with `keep_test`. Never weaken a test to make it pass.

## Runtime answer check (`check:`)
```yaml
check: {judge: It names a source for each number, rounds: 3}
```
Also supports `has`, `lacks`, `uses`, `avoids`, `returns`. Add only when asked; never weaken or remove an existing check.
