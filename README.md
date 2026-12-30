<div align="center">

# Solarpegel

**Ask your balcony power station what it is doing.**<br>
A small local MCP server for the Solakon ONE. Your AI assistant reads the device in your home network
and says what is going on. No account, no cloud of ours, read-only.

[Quick start](#quick-start) · [What you can ask](#what-you-can-ask) · [Tools](#tools) ·
[Registers](docs/registers.md) · [Deutsch](README.de.md)

</div>

> *"Why is nothing coming out right now?"*
>
> Nothing is delivered. The battery is at 19 %, the configured lower limit is 20 %.

This is how the tool `explain_state` answers. Every explanation says whether it follows directly from the readings
(`measured`) or is a conclusion (`likely`).

## Quick start

You need Python 3.11 or newer on a computer in the same network as the ONE, and the address of the ONE (your router
shows it). Give the ONE a fixed address there.

```bash
git clone https://github.com/solarpegel/solarpegel && cd solarpegel
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/solarpegel --ip 192.168.1.50
```

The first start prints a ready `claude mcp add …` command with your access token. Run it where Claude Code runs,
then ask: *"What is my balcony power station doing right now?"*

**Docker**, for example on a NAS:

```bash
SOLARPEGEL_IP=192.168.1.50 docker compose -f compose.example.yml up -d
docker compose -f compose.example.yml logs     # shows the command once
```

**Without a device**, with invented values:

```bash
.venv/bin/python tools/simulator.py --port 1502 &
.venv/bin/solarpegel --ip 127.0.0.1 --modbus-port 1502 --data /tmp/solarpegel-demo
```

All options: `solarpegel --help`.

## What you can ask

- *"Why is nothing coming out although the sun is shining?"* (`explain_state`)
- *"How much did the plant produce this week?"* (`get_energy`)
- *"Did it recharge from the grid last night?"* (`find_losses`)
- *"Did anything fail while I was away?"* (`get_events`, `get_data_gaps`)

## Tools

| Tool | Purpose |
|---|---|
| `status` | Current state |
| `explain_state` | Why is the plant doing this? |
| `get_readings` | All live values |
| `get_device` | Device information |
| `get_history` | History |
| `get_energy` | Energy in kWh |
| `find_losses` | Where does energy get lost? |
| `get_data_gaps` | Gaps in the recording |
| `get_events` | Alarms and events |
| `get_settings` | Settings of the device |
| `get_preferences` | Warning levels |
| `export_data` | Export as CSV |
| `diagnose` | Connection check |
| `set_preferences` | Store warning levels |
| `create_report` | Report for support |

Signs: `battery_w` positive = discharging, `meter_w` positive = import, `output_w` positive = delivered to the house.

## Good to know

- **Early version.** Tested with the simulator in this repository and for a few minutes on one real ONE.
  Reports are welcome.
- **Read-only.** There is no code here that writes to the ONE.
- **Only published registers.** It uses registers that the
  [official Home Assistant integration](https://github.com/solakon-de/solakon-one-homeassistant) publishes. Grid import
  and export of the whole house in kWh are therefore missing. If you run Home Assistant and want values and switches,
  use that integration.
- **The history starts when you start it.** One row per minute in SQLite. Nothing is deleted.
- **Your assistant's provider sees the answers.** The server itself contacts only your ONE. What the assistant asks
  goes to the provider of the assistant.
- **Home network only.** It listens on `127.0.0.1` by default. With `--host 0.0.0.0` other machines in your network
  can connect; the connection is not encrypted, so never open it with a port forwarding rule.
- **Assistants on the web and on the phone** cannot reach a server in your home network. Claude Code can.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), and [SECURITY.md](SECURITY.md) for vulnerabilities.

## Licence

[Apache-2.0](LICENSE). It does not cover the name "Solarpegel" and the logo: forks are welcome under another name.
Independent project, not affiliated with Solakon; see [NOTICE](NOTICE).

Made by Jürgen Koller Software GmbH. Imprint: <https://juergenkoller.software/en/imprint.html>
