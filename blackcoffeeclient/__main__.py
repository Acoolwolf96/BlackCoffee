"""Entry point for BlackCoffee CLI"""


import argparse


from blackcoffeeclient.cli import BlackCoffeeCLI
from blackcoffeeclient.client import CommandClient
from blackcoffeeclient.transport import (
TCPTransport,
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

    for port in (args.command_port, args.ack_port, args.response_port):
        if not 1 <= port <= 65535:
            parser.error("Port number must be between 1 and 65535")

    transport = TCPTransport(
        host=args.host,
        command_port=args.command_port,
        ack_port=args.ack_port,
        response_port=args.response_port,
    )

    client = CommandClient(transport)
    cli = BlackCoffeeCLI(client)

    try:
        cli.do_connect("")
        cli.cmdloop()
    except KeyboardInterrupt:
        print("\nExiting BlackCoffee...")

    finally:
        transport.disconnect()


if __name__ == "__main__":
    main()