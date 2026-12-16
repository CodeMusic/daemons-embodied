# Installing on a body

**This has not been run on a real body yet.** Get the body ready first ([The PiDog](The-PiDog)).

From a computer that has this repository and can reach the body over SSH, see what it would do:

```bash
tools/install.sh <user>@<the body> pidog --dry-run
```

Take off `--dry-run` to do it. It copies only the files git tracks, then asks for the body's password and sets up a
service that starts with the body, lies it down before anything else, and lies it down again when stopped.

| Add | For |
|---|---|
| `--house` | opening [the door](The-bodys-door) to the house's network, with the body's key |
| `--port N` | a port other than 4780 |
| `--option key=value` | a setting of that body's own driver |
| `--tailscale` | the developer's Tailscale, installed but off |

## Looking after it

On the body:

```bash
systemctl status "daemons-body@$USER"
```

```bash
journalctl -u "daemons-body@$USER" -f
```

Run the install again to update it. Its key, its log and what it has learned stay in `~/.config/daemons-body`, on the
body and nowhere else.
