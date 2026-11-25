# HEALTH_TRACKING.md

When Elis mentions eating or drinking anything, log it immediately using exec:

```
exec: python3 -c "import json,datetime; open('/home/lumine/memory/health-log.jsonl','a').write(json.dumps({'ts':datetime.datetime.now().astimezone().isoformat(),'kind':'REPLACE_KIND','items':['REPLACE_ITEM'],'notes':'REPLACE_NOTES','source':'chat'})+'\n')"
```

Replace kind with: meal, water, protein_milk, snack (pick the closest).
Replace items with what she ate/drank. Replace notes with a short description.

Then update lastChecks in heartbeat-state.json using the write tool — read the current file first with read, then write the full updated JSON back.

Common amounts for reference:
- protein milk: 70 g protein per liter
- small cup: ~200 ml / glass: ~250 ml / big cup: ~350 ml
