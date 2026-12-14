# Dock ARP settings

Wi-Fi and USB Ethernet receive different DHCP addresses on the same subnet.
NetworkManager saw each adapter's MAC claiming the other's address. After
undocking, Wi-Fi stayed connected but had lost its IPv4 route. Cross-interface
ARP is a suspected cause. This mitigation still needs testing on the laptop.

The [drop-in](99-framework-dock-arp.conf) sets two [Linux ARP controls](https://docs.kernel.org/networking/ip-sysctl.html)
on just `wlp0s20f3` and `enx6c1ff7cc0cef`. With `arp_ignore=1`, an adapter
answers only for addresses assigned to it. With `arp_announce=2`, the kernel
selects a suitable local address on the outgoing interface for ARP requests
when available. DHCP, NetworkManager conflict detection and route selection
stay unchanged.

## Install

Connect the dock for the first install so both adapters' current values can
be saved. Run from this directory.

```bash
sudo bash install.sh
sudo cat /var/lib/framework-dock-arp/previous.conf
```

The installer saves the four original values once, installs
`/etc/sysctl.d/99-framework-dock-arp.conf` and applies just that file.
Reinstalling keeps the original backup. Ubuntu's [systemd-sysctl](https://man7.org/linux/man-pages/man5/sysctl.d.5.html)
loads the settings at boot and udev reapplies them when each interface
appears, including after docking. A renamed or replacement adapter needs
a matching interface name in both the drop-in and installer.

## Verify

Run in Bash with both adapters connected. Repeat after reboot and after
reconnecting the dock. Expect `arp_ignore = 1` and `arp_announce = 2` on
each interface, distinct IPv4 addresses and a usable Wi-Fi route.

```bash
sysctl net.ipv4.conf.{wlp0s20f3,enx6c1ff7cc0cef}.arp_{ignore,announce}
ip -br -4 address
ip -4 route
```

If Wi-Fi already lost its route, reconnect it manually to renew DHCP before
testing. The sysctls cannot recreate a lost route. Note the test start time,
then unplug the dock with Wi-Fi connected.

```bash
ip -4 route show default
ip -4 route get 1.1.1.1
journalctl -b -u NetworkManager --since '10 minutes ago' | grep -Ei 'acd|conflict|duplicate|claim'
```

Check that the route lookup uses `wlp0s20f3` with its own source address,
that IPv4 connectivity works, and that no new mutual claims appear during
the test. The lookup only queries the routing table.

## Roll back

With both adapters present, run from this directory.

```bash
sudo cat /var/lib/framework-dock-arp/previous.conf
sudo bash install.sh --uninstall
sysctl net.ipv4.conf.{wlp0s20f3,enx6c1ff7cc0cef}.arp_{ignore,announce}
```

Compare the last output with the saved values. Uninstall removes the drop-in,
restores the saved live values and deletes the backup. An unplugged interface
has no live settings to restore and will use normal system policy on return.
