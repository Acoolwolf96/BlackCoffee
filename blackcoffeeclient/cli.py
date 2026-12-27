"""Interactive command line interface for BlackCoffee."""

import cmd
import os
import sys

from blackcoffeeclient.client import (
    CommandClient, CommandResult, CommandExecutionError
)
from blackcoffeeclient.satellite import MetricID

from blackcoffeeclient.transport import (
TransportError
)
from blackcoffeeclient.messages import MessageKind

# Terminal colours.
RESET = "\033[0m"
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
CYAN = "\033[96m"

# Supported metric names and display formats.
METRICS = {
    "temperature": (MetricID.OBC_TEMPERATURE, ".2f", "°C"),
    "battery": (MetricID.BATTERY_VOLTAGE, "d", "mV"),
    "uptime": (MetricID.UPTIME, "d", "s"),
    "reset_count": (MetricID.RESET_COUNT, "d", ""),
}

class BlackCoffeeCLI(cmd.Cmd):
    """Provide an interactive operator interface"""

    intro = (
        "Black Coffee CLI v1.0\n"
        "Type 'help' to list commands.\n"
    )


    prompt = "blackcoffee> "


    def __init__(self, client: CommandClient):
        super().__init__()
        self.client = client

        self.commands_succeeded = 0
        self.commands_failed = 0

        self.use_color = (
            sys.stdout.isatty()
            and os.environ.get("TERM", "") != "dumb"
            and "NO_COLOR" not in os.environ
            and os.name != "nt"
        )

        if self.use_color:
            try:
                import readline
            except ImportError:
                pass
            else:
                self.prompt = (
                    f"\001{CYAN}\002blackcoffee> \001{RESET}\002"
                )

    def emptyline(self) -> None:
        """Ignore empty command input"""
        pass

    def do_exit(self, arg: str) -> bool:
        """Disconnect and exit the application"""
        if arg.strip():
            print("Usage: exit")
            return False
        self.client.transport.disconnect()
        print("Disconnected")
        return True

    def do_EOF(self, arg: str) -> bool:
        """Handle end of input and exit safely"""
        print()
        return self.do_exit(arg)

    def do_connect(self, arg: str) -> None:
        """Establish all three TCP connections"""
        if arg.strip():
            print("Usage: connect")
            return
        if self.client.transport.connected:
            print(self._color("Already connected.", YELLOW))
            return

        try:
            self.client.transport.connect()
            print(self._color("[ OK ]", GREEN), "All three channels connected")
        except TransportError as exc:
            print(self._color("[FAIL]", RED), str(exc))

    def do_disconnect(self, arg: str) -> None:
        """Close all three TCP connections"""
        if arg.strip():
            print("Usage: disconnect")
            return
        if not self.client.transport.connected:
            print(self._color("Already disconnected.", YELLOW))
            return

        self.client.transport.disconnect()
        print(self._color("[ OK ]", GREEN), "All three channels disconnected")


    def do_clear(self, arg: str) -> None:
        """Clear the terminal screen"""
        os.system("cls" if os.name == "nt" else "clear")


    def _color(self, text: str, color: str) -> str:
        """Apply terminal color"""
        if not self.use_color:
            return text

        return f"{color}{text}{RESET}"

    def _report_failure(self, error: CommandExecutionError) -> None:
        """Display the failed communication stage."""
        self.commands_failed += 1

        print(self._color("[FAIL]", RED), str(error))

        if error.ack is not None:
            print(self._color("[ OK ]", GREEN), "ACK received")

        if not self.client.transport.connected:
            print(self._color("[INFO]", BLUE), "Disconnected")
            print("Use 'connect' to reconnect.")

    def _report_result(self, result: CommandResult) -> None:
        """Display communication status and timing"""
        if result.success:
            self.commands_succeeded += 1
        else:
            self.commands_failed += 1

        print(self._color("[ OK ]", GREEN), "Command transmitted")
        print(self._color("[ OK ]", GREEN), "ACK received")
        print(self._color("[ OK ]", GREEN), "Response validated")

        if not result.success:
            print(
                self._color("[FAIL]", RED),
                result.response.error_code.name,
            )

        print(
            self._color("[INFO]", BLUE),
            f"Total elapsed: {result.total_elapsed_ms:.2f} ms",
        )


    def do_ping(self, arg: str) -> None:
        """Send a PING command"""
        if arg.strip():
            print("Usage: ping")
            return

        if not self.client.transport.connected:
            print(self._color("[FAIL]", RED), "Not connected")
            return

        try:
            result = self.client.ping()
            self._report_result(result)

            if result.success:
                print()
                print(self._color("PONG", GREEN))
                print()

        except CommandExecutionError as exc:
            self._report_failure(exc)


    def do_get_metric(self, arg: str) -> None:
        """Retrieve a metric: temperature, battery, uptime, reset_count."""
        name = arg.strip().lower()

        if name not in METRICS:
            print("Usage: get_metric <metric>")
            print("Available metrics:", ", ".join(METRICS))
            return

        if not self.client.transport.connected:
            print(self._color("[FAIL]", RED), "Not connected")
            return

        metric_id, value_format, unit = METRICS[name]

        try:
            result = self.client.get_metric(metric_id)
            self._report_result(result)

            if result.success:
                value = format(result.response.value, value_format)
                output = f"{value} {unit}".rstrip()

                print()
                print(self._color(output, GREEN))
                print()
        except CommandExecutionError as exc:
            self._report_failure(exc)


    def do_status(self, arg: str) -> None:
        """Display connection status and communication statistics"""
        if arg.strip():
            print("Usage: status")
            return

        transport = self.client.transport
        history = self.client.message_history

        total = self.commands_succeeded + self.commands_failed

        print("\nConnection")
        print("_" * 40)

        if transport.connected:
            print("Status:", self._color("Connected", GREEN))
        else:
            print("Status:", self._color("Disconnected", RED))

        print(f"Host:               {transport.host}")
        print(f"Command port:       {transport.command_port}")
        print(f"ACK port:           {transport.ack_port}")
        print(f"Response port:      {transport.response_port}")

        print("\nCommand statistics")
        print("_" * 40)
        print(f"Commands executed:      {total}")
        print(f"Commands succeeded:     {self.commands_succeeded}")
        print(f"Commands failed:        {self.commands_failed}")


        if total:
            success_rate = self.commands_succeeded / total * 100
            print(f"Success rate:           {success_rate:.2f}%")
        else:
            print("Success rate:           N/A")

        print("\nAdditional messages")
        print("_" * 40)
        print(f"Unmatched ACKs:       {self.client.unmatched_ack_count}")
        print(f"Messages recorded:    {history.total_recorded}")
        print(f"Messages retained:    {len(history.messages)}")
        print(f"Messages evicted:     {history.evicted_count}")
        print(f"Unrecognized:         {history.count(MessageKind.UNRECOGNIZED)}")
        print()

    def do_messages(self, arg: str) -> None:
        """Display retained additional messages."""
        if arg.strip():
            print("Usage: messages")
            return

        history = self.client.message_history

        if not history.messages:
            print("No additional messages retained.")
            return

        print("\nAdditional messages")
        print("-" * 40)

        for message in history.messages:
            print(f"Type:         {message.kind.value}")
            print(f"Packet type:  0x{message.packet_type:02X}")
            print(f"Sequence:     {message.frame.sequence}")
            print(f"Timestamp:    {message.frame.timestamp}")
            print(f"Raw packet:   {message.frame.payload.hex(' ').upper()}")
            print()

        print(f"Messages retained: {len(history.messages)}")
        print()
