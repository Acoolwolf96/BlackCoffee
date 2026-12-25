"""Entry point for BlackCoffee CLI"""


import argparse

from blackcoffeeclient import transport
from blackcoffeeclient.cli import BlackCoffeeCLI, GREEN, RED
from blackcoffeeclient.client import CommandClient
from blackcoffeeclient.transport import (
TCPTransport,
TransportError,
DEFAULT_HOST,
COMMAND_PORT,
ACK_PORT,
RESPONSE_PORT,
)


def main() -> None:
    """Initiate the client and start the CLI"""

    parser = argparse.ArgumentParser(description="BlackCoffee CLI")


    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--command-port", type=int, default=COMMAND_PORT)
    parser.add_argument("--ack-port", type=int, default=ACK_PORT)
    parser.add_argument("--response-port", type=int, default=RESPONSE_PORT)

    args = parser.parse_args()

    transport = TCPTransport(
        host=args.host,
        command_port=args.command_port,
        ack_port=args.ack_port,
        response_port=args.response_port,
    )

    client = CommandClient(transport)
    cli = BlackCoffeeCLI(client)

    try:
        try:
            transport.connect()
            print(cli._color("[ OK ]", GREEN), "All three channels connected")
        except TransportError as exc:
            print(cli._color("[FAIL]", RED), str(exc))

        cli.cmdloop()

    except KeyboardInterrupt:
        print("\nExiting BlackCoffee...")

    finally:
        transport.disconnect()


if __name__ == "__main__":
    main()