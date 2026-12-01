import errno
import socket
from unittest.mock import patch

import pytest

from src.cli import HOST, _listen


def test_busy_port_gets_a_separate_loopback_listener() -> None:
    with socket.create_server((HOST, 0)) as first:
        preferred = first.getsockname()[1]
        with _listen(preferred) as second:
            assert second.getsockname()[0] == HOST
            assert second.getsockname()[1] != preferred
            with socket.create_connection(second.getsockname(), timeout=2) as client:
                assert client.getpeername() == second.getsockname()
    with _listen(preferred) as available:
        assert available.getsockname() == (HOST, preferred)


def test_unrelated_bind_error_is_reported() -> None:
    with patch("socket.create_server", side_effect=PermissionError(errno.EACCES, "denied")) as bind:
        with pytest.raises(PermissionError):
            _listen(8000)
        bind.assert_called_once_with((HOST, 8000))
