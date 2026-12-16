# The body's door

A running body answers six requests, on port 4780.

| Request | What it does |
|---|---|
| `GET /body/sheet` | what this body is: its joints, senses, lights and limits |
| `GET /body/status` | its cell, its posture, what it is doing, whether ROAM is on, and any question it is asking |
| `GET /body/repertoire` | every action it knows |
| `POST /body/do` | one action, through the gate |
| `POST /body/say` | a line with actions in braces, performed |
| `POST /body/stop` | STOP |

```bash
curl -s localhost:4780/body/do -d '{"name": "nod", "by": "person"}'
```

```bash
curl -s -X POST localhost:4780/body/stop
```

**`by`** says whose words these are. Use `person` only for what a person typed, tapped or said. Without it they are taken
for a model's, and [two minds must agree](The-gate-and-STOP). **`asked`** is what was said to the daemon, for those minds
to read.

## Who may ask

- **The body itself**: always.
- **The house's network**: only if the door was opened to it, and only with the body's key, sent as
  `Authorization: Bearer <key>`. The key is made on the body, in its own folder, and never printed.
- **STOP needs no key.** Anyone who can reach the door may stop it.
