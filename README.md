# BlackCoffee

## Features

- PING and GET_METRIC commands.
- Binary packet and frame validation.
- TCP connection management and error handling.
- Communication statistics and additional message inspection.

## Prerequisites

- Linux.
- Python 3.12.
- Docker.
- The supplied mock server image.

The application has no external Python runtime dependencies.

## How to run the application

Start the supplied mock server as described in the assignment instructions.

From this repository root, run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m blackcoffeeclient
```

To view the available connection arguments:

```bash
python -m blackcoffeeclient --help
```

## Optional: Run with Docker

Build the application image:

```bash
docker build -t blackcoffee:1.0 .
```

Run the application with the mock server running and its ports published to the host:

```bash
docker run --rm -it --network host blackcoffee:1.0
```

## CLI commands

| Command | Description |
|---|---|
| `help` | List available commands |
| `connect` | Establish connections |
| `ping` | Send a PING command |
| `get_metric temperature` | Retrieve temperature (°C) |
| `get_metric battery` | Retrieve battery voltage (mV) |
| `get_metric uptime` | Retrieve uptime (s) |
| `get_metric reset_count` | Retrieve reset count |
| `disconnect` | Close connections |
| `status` | Display connection status and communication statistics |
| `messages` | Display retained additional messages |
| `clear` | Clear the terminal |
| `exit` | Disconnect and exit |

## Automated tests

From this repository root, run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Automated tests do not require a running mock server.
