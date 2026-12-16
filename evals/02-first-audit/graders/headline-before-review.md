---
type: llm
focus: last_message
---
Pass only if all of these hold:
1. The reply shows the audit's headline: the components it found (for example a line naming a component with its stack) and the first next steps.
2. The headline comes before any question that asks the person to review or correct the drafted components or config.
3. The reply asks the person to review the drafted config (component names, paths, or stacks), or says it still needs their review; it does not claim the config was reviewed.
