---
paths:
  - "tests/**/*.py"
---

# Test rules

- Expected values come from the spec, never from running the code and copying its output.
- Name tests `test_<behavior>_<condition>`. Assert issue codes, counts, row numbers, and exit codes, not message wording.
- Use `tmp_path`. Never write into the repository. No network, no sleeps, no real clock or randomness: inject them.
- Each rule needs a passing case, a failing case, and its boundary.
- Always consider: empty file, header only, BOM, CRLF, quoted newline, non-ASCII, very long field, wrong field count.
- Mock only the clock, ID generator, and filesystem failures. Use real files otherwise.
- Tests must pass on Windows, Linux, and macOS.
