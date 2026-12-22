from typing import Any

import pytest

from device_proxy.model import Connection, ValidationError

TCP: dict[str, Any] = {"name": "Device", "port": 8443, "kind": "tcp", "host": "192.168.1.5"}


def _errors(**values: Any) -> set[str]:
    with pytest.raises(ValidationError) as err:
        Connection.from_dict({**TCP, **values})
    return set(err.value.errors)


def test_old_config_has_no_tls() -> None:
    c = Connection.from_dict(TCP)
    assert c.tls_device is False
    assert c.tls_app is False
    assert (c.tls_verify, c.tls_cert) == ("pin", "own")
    assert (c.tls_ssl_cert, c.tls_ssl_key) == ("fullchain.pem", "privkey.pem")


def test_tls_settings_survive_saving() -> None:
    c = Connection.from_dict(
        {
            **TCP,
            "tls_device": True,
            "tls_verify": "verify",
            "tls_app": True,
            "tls_cert": "ssl",
            "tls_ssl_cert": "own.crt",
            "tls_ssl_key": "own.key",
        }
    )
    assert Connection.from_dict(c.to_dict()) == c


def test_tls_app_needs_tls_device() -> None:
    assert _errors(tls_app=True) == {"tls_app"}


@pytest.mark.parametrize("name", ["tls_device", "tls_app"])
def test_tls_only_for_tcp(name: str) -> None:
    assert name in _errors(kind="modbus", **{name: True})


def test_unknown_verify() -> None:
    assert _errors(tls_verify="x") == {"tls_verify"}


def test_unknown_cert() -> None:
    assert _errors(tls_cert="x") == {"tls_cert"}


@pytest.mark.parametrize("field", ["tls_ssl_cert", "tls_ssl_key"])
@pytest.mark.parametrize("bad", ["../x.pem", "/etc/x", "a\\x.pem", "", ".", "..", "x\0.pem"])
def test_ssl_file_names(field: str, bad: str) -> None:
    assert _errors(tls_cert="ssl", **{field: bad}) == {field}
