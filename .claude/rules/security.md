---
paths:
  - "src/ori/infrastructure/**/*.py"
  - "src/ori/cli/**/*.py"
---

# Security rules

- Treat YAML, CSV, run records, and CLI arguments as untrusted.
- YAML: safe loader subclass; reject duplicate keys, anchors, and aliases; check size before parsing.
- Validate run IDs against the spec regex before building a path. Resolve and confirm the result stays inside the runs directory.
- Strip control characters from untrusted text before printing it to a terminal.
- Never print or store environment variables.
- Create files without overwriting unless the spec says replace.
