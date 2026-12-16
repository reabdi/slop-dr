---
paths:
  - "web/src/panel/**"
---
# Message panel

## Sub-features
- reveal-message: clicking "Show message" reveals the lantern message

## How to get to it (user POV)
Open the home page; the "Show message" button is under the heading.

## Driving it
```bash
control open index.html
control click '[data-testid="reveal"]'
control wait-settle
control eval 'document.querySelector("[data-testid=\"message\"]").hidden'
```
The end state is the message paragraph visible, so the `eval` prints `false`.

## Gotchas
The message is in the page from the start but hidden; check `hidden`, not whether the text exists.
