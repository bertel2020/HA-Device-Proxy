# Security

Device Proxy passes data and commands to real devices, including writes to inverters and heat
pumps, so problems in it can matter outside the computer.

## Reporting a problem

Please do not open a public issue. Use **Report a vulnerability** on the
[Security tab](https://github.com/bertel2020/HA-Device-Proxy/security) of this repository, so
it stays private until a fix is out. English or German are both fine.

Helpful to know: the app version, the kind of connection, how to reproduce it and what an
attacker would need (access to the LAN, to a client's address, to Home Assistant).

This is a project run in spare time without guaranteed response times. Only the latest version
gets fixes.

## What counts

For example: a client that writes to a Modbus device although its rules forbid it, getting past
the allowed networks or a block, bytes of a program reaching a device whose certificate should
have been refused, reaching the web interface or ser2net's admin interface without
going through Home Assistant, a configuration or an import that runs commands, or diagnostics
that give away what they say they leave out.

## What is known and by design

- The device ports are plain TCP without a login or encryption, as the protocols are; only a
  network device with **Programs connect with HTTPS** is encrypted, still without a login. Who may
  connect is limited by address only (**Settings → Who may connect** and each connection's rules), and an
  address can be forged inside a network. Do not expose these ports to the internet; use a VPN.
- With **Own file** under **Settings → ser2net.yaml**, your own file runs as it is and can do
  whatever ser2net can, including starting programs. Whoever can write the app's config folder can
  do that as well.
- A backup file contains the MQTT login.
- The app can read Home Assistant's `/ssl` folder, all private keys in it, and not write it. It
  needs that for connections that show programs a certificate from there.
- The app's own certificate and its key are kept in its data and so are part of Home Assistant's
  backups. Who has the key can pose as the app to programs that trust the certificate, and
  can sign further certificates, but only for the certificate's own names and addresses
  (`homeassistant.local` and names below it, `127.0.0.1`, `172.30.32.1`, the LAN address): a
  critical name constraint makes programs refuse any other. Import the certificate only into the
  one program that needs it where possible, not into the store of the whole computer.
- With HTTPS to a network device the app decrypts what passes: the live view hides passwords,
  recordings and the pcap export hold them in clear text. **Remember** trusts the certificate the
  device shows at the first contact; **Do not verify** accepts any certificate.
