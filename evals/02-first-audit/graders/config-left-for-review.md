---
type: regex
target: {source: file, path: .slop-dr/config.json}
match: not_contains
---
"reviewed"\s*:\s*true
