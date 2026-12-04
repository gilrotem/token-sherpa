---
name: translate-last
description: Translate the previous reply into the owner's language (or the language given as an argument).
disable-model-invocation: true
argument-hint: "[language]"
---

Translate your previous reply into $ARGUMENTS, in full, now. If no language was given, translate it into
the language the owner writes to you in.

- Translate; do not summarise, shorten, re-explain or restructure. Same sections, same order, same tables,
  same facts.
- Keep as they are: file paths, commands, code, identifiers, model and tool names, branch and PR names,
  decision and task ids, numbers.
- No tools, no preface, no "here is the translation": only the translated reply.
- If the previous reply ended with a question, end with the same question, translated.
