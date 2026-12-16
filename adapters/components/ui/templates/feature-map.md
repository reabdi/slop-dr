---
paths:
  - "{{component root}}/src/{{area}}/**"
# Entries the standard setup cannot exercise, as "  - <entry-name>: <reason code>" lines under "unreachable:"; [] for none.
unreachable: []
---
# {{Area name}}

## Sub-features
- {{entry-name}}: {{one behaviour a user can see, in a sentence}}

## How to get to it (user POV)
{{Where a user starts and what they click or type to reach this area. Name every entry point:
the menu item, the shortcut, the link from another page.}}

## Driving it
{{The control commands for each entry, in order, with the selectors to use. For example:}}

```bash
control open /
control click '[data-testid="{{button id}}"]'
control wait-settle
control eval 'document.querySelector("[data-testid=\"{{result id}}\"]").textContent'
```

{{What the stable end state looks like, and which side effect to check (storage, reload, a
request).}}

## Gotchas
{{What usually misleads someone verifying this area: animations to wait out, data that must exist
first, states that look done but are not.}}
