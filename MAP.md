# MAP — token-sherpa
<!-- Data only: places, aliases, read recipes. No state, numbers or instructions. -->

## Outputs

| Owner says | Path | Read / status |
|---|---|---|
| מדידה שבועית / weekly measure / week over week | `tools/measure/weekly.py` | `python tools/measure/weekly.py --a <from>:<to> --b <from>:<to>`; how to read: `docs/MEASURE.md` |
| מדידת טוקנים / usage, startup, launches | `tools/measure/` | one script per question; table in `docs/MEASURE.md` |
| הגארדים / hooks / guards | `hooks/` | run in place from settings.json; rules in `docs/GUARDS.md` |
| מפת ניתוב / routing map tools | `tools/routing/` | `docs/ROUTING.md` |
| בדיקות / tests | `tests/` | `python tests/test_routing.py`, `python tests/test_weekly.py` |
