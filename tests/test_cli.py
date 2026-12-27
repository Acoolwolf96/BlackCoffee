"""Tests for the CLI."""

from unittest.mock import Mock

import pytest

from blackcoffeeclient.cli import BlackCoffeeCLI
from blackcoffeeclient.client import CommandClient, CommandExecutionError
from blackcoffeeclient.transport import TCPTransport, TransportError
from blackcoffeeclient.satellite import MetricID, ErrorCode
from blackcoffeeclient.ground_station import GroundStationFrame
from blackcoffeeclient.messages import classify_message

@pytest.fixture
def cli():
    """Create a CLI with a mocked transport."""
    transport = Mock(spec=TCPTransport)
    transport.connected = True

    transport.host = "127.0.0.1"
    transport.command_port = 5001
    transport.ack_port = 5002
    transport.response_port = 5003

    client = CommandClient(transport)

    interface = BlackCoffeeCLI(client)
    interface.use_color = False
    interface.prompt = "blackcoffee> "

    return interface


def test_connect(cli, capsys):
    cli.client.transport.connected = False

    cli.do_connect("")

    cli.client.transport.connect.assert_called_once()
    assert "[ OK ]" in capsys.readouterr().out


def test_already_connected(cli, capsys):
    cli.do_connect("")

    cli.client.transport.connect.assert_not_called()
    assert "Already connected" in capsys.readouterr().out


def test_connect_failure(cli, capsys):
    cli.client.transport.connected = False
    cli.client.transport.connect.side_effect = TransportError(
        "Connection refused"
    )

    cli.do_connect("")

    output = capsys.readouterr().out

    assert "[FAIL]" in output
    assert "Connection refused" in output


def test_disconnect(cli, capsys):
    cli.do_disconnect("")

    cli.client.transport.disconnect.assert_called_once()
    assert "[ OK ]" in capsys.readouterr().out


def test_already_disconnected(cli, capsys):
    cli.client.transport.connected = False

    cli.do_disconnect("")

    cli.client.transport.disconnect.assert_not_called()
    assert "Already disconnected" in capsys.readouterr().out

def make_result(value=None):
    """Create a successful command result."""
    result = Mock()
    result.success = True
    result.total_elapsed_ms = 600.0
    result.response.value = value

    return result

def test_ping_success(cli, capsys):
    cli.client.ping = Mock(return_value=make_result())

    cli.do_ping("")

    cli.client.ping.assert_called_once_with()

    output = capsys.readouterr().out

    assert "PONG" in output
    assert "[FAIL]" not in output
    assert cli.commands_succeeded == 1
    assert cli.commands_failed == 0


def test_ping_failure(cli, capsys):
    cli.client.ping = Mock(
        side_effect=CommandExecutionError(
            "ACK reception", "ACK receive timeout"
        )
    )

    cli.do_ping("")

    output = capsys.readouterr().out

    assert "[FAIL]" in output
    assert "ACK receive timeout" in output
    assert "PONG" not in output
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 1


def test_ping_invalid_argument(cli, capsys):
    cli.client.ping = Mock()

    cli.do_ping("123")

    cli.client.ping.assert_not_called()
    assert "Usage: ping" in capsys.readouterr().out
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 0


def test_ping_disconnected(cli, capsys):
    cli.client.transport.connected = False
    cli.client.ping = Mock()

    cli.do_ping("")

    cli.client.ping.assert_not_called()
    assert "Not connected" in capsys.readouterr().out
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 0

@pytest.mark.parametrize(
    "name, metric_id, value, expected",
    [
        ("temperature", MetricID.OBC_TEMPERATURE, 23.456, "23.46 °C"),
        ("battery", MetricID.BATTERY_VOLTAGE, 3754, "3754 mV"),
        ("uptime", MetricID.UPTIME, 142, "142 s"),
        ("reset_count", MetricID.RESET_COUNT, 3, "3"),
    ],
)
def test_get_metric_success(cli, capsys, name, metric_id, value, expected):
    cli.client.get_metric = Mock(return_value=make_result(value))

    cli.do_get_metric(name)

    cli.client.get_metric.assert_called_once_with(metric_id)

    output = capsys.readouterr().out

    assert expected in output.splitlines()
    assert "[FAIL]" not in output
    assert cli.commands_succeeded == 1
    assert cli.commands_failed == 0

def test_get_metric_failure(cli, capsys):
    cli.client.get_metric = Mock(
        side_effect=CommandExecutionError(
            "Response reception", "Response receive timeout",
            ack=GroundStationFrame(42, 1000, b""),
        )
    )

    cli.do_get_metric("battery")

    output = capsys.readouterr().out

    assert "[FAIL]" in output
    assert "ACK received" in output
    assert "Response receive timeout" in output
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 1


@pytest.mark.parametrize("argument", ["", "invalid"])
def test_get_metric_invalid_argument(cli, capsys, argument):
    cli.client.get_metric = Mock()

    cli.do_get_metric(argument)

    cli.client.get_metric.assert_not_called()
    assert "Usage: get_metric" in capsys.readouterr().out
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 0


def test_get_metric_disconnected(cli, capsys):
    cli.client.transport.connected = False
    cli.client.get_metric = Mock()

    cli.do_get_metric("battery")

    cli.client.get_metric.assert_not_called()
    assert "Not connected" in capsys.readouterr().out
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 0

def test_satellite_error(cli, capsys):
    result = make_result()
    result.success = False
    result.response.error_code = ErrorCode.UNKNOWN_METRIC

    cli.client.get_metric = Mock(return_value=result)

    cli.do_get_metric("battery")

    output = capsys.readouterr().out

    assert "Response validated" in output
    assert "[FAIL]" in output
    assert "UNKNOWN_METRIC" in output
    assert cli.commands_succeeded == 0
    assert cli.commands_failed == 1

def test_status_no_commands(cli, capsys):
    cli.do_status("")

    output = capsys.readouterr().out

    assert "Connected" in output
    assert "127.0.0.1" in output
    assert "N/A" in output


def test_status_statistics(cli, capsys):
    cli.commands_succeeded = 2
    cli.commands_failed = 1

    cli.do_status("")

    output = capsys.readouterr().out

    assert "66.67%" in output


def test_status_disconnected(cli, capsys):
    cli.client.transport.connected = False

    cli.do_status("")

    assert "Disconnected" in capsys.readouterr().out

def test_messages_empty(cli, capsys):
    cli.do_messages("")

    output = capsys.readouterr().out

    assert "No additional messages retained" in output


def test_messages_retained(cli, capsys):
    frame = GroundStationFrame(
        sequence=1016,
        timestamp=1798235471625,
        payload=bytes.fromhex("7E 90 04 F5 3F 00 00 C8"),
    )

    message = classify_message(frame)
    cli.client.message_history.record(message)

    cli.do_messages("")

    output = capsys.readouterr().out

    assert "Unrecognized message" in output
    assert "0x90" in output
    assert "1016" in output
    assert "1798235471625" in output
    assert "7E 90 04 F5 3F 00 00 C8" in output
    assert len(cli.client.message_history.messages) == 1

def test_empty_input_does_not_repeat(cli):
    cli.client.ping = Mock(return_value=make_result())

    cli.onecmd("ping")
    cli.onecmd("")

    cli.client.ping.assert_called_once_with()

@pytest.mark.parametrize("command", ["exit", "EOF"])
def test_exit(cli, command):
    result = cli.onecmd(command)

    assert result is True
    cli.client.transport.disconnect.assert_called_once()

@pytest.mark.parametrize("command", ["connect", "disconnect", "exit"])
def test_invalid_connection_command_argument(cli, capsys, command):
    cli.client.transport.connected = command != "connect"

    result = cli.onecmd(f"{command} invalid")

    cli.client.transport.connect.assert_not_called()
    cli.client.transport.disconnect.assert_not_called()

    assert f"Usage: {command}" in capsys.readouterr().out
    assert not result

