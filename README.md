# PeerPort 1.3.3

PeerPort runs on the sender’s computer and serves selected files over direct HTTP or HTTPS. The recipient can use a browser, IDM’s **Add URL** dialog, or another download manager. A direct link supports parallel byte-range requests and resume while the link and original file remain available.

[Download the Windows x64 build](https://github.com/TheGameOnAddict/PeerPort/releases/latest). Choose the installer for a Start menu shortcut and uninstall entry, or the portable executable to run without installing. GitHub Actions builds both from the release tag and publishes their SHA-256 checksums. PeerPort is licensed under the [GNU General Public License v3.0](LICENSE).

## Start sharing

1. On 64-bit Windows, double-click **PeerPort.exe**. It opens a dedicated window using Microsoft Edge WebView2. Python and the Tor group component are bundled. To run from source on Windows, macOS, or Linux, install Python 3.10 or newer and run `python3 peerport.py` or `py -3 peerport.py` to open the browser dashboard. Source users who choose Tor groups need a tor executable on PATH.
2. Select **Share a file** to choose one or more files in the Windows picker, or drop files from File Explorer onto **Shares**. Copy a link and keep the app running during the transfer. Enable **Close to tray** under **Settings → Application** to keep serving downloads when you click ×. Hold Shift while clicking × to quit, or use **Quit PeerPort** from the tray icon.

The source dashboard opens at `http://127.0.0.1:3000`. Download requests use TCP port **8765** by default. The app reads the original file directly from disk and has no configured file-size limit. PeerPort saves the selected download address, file links, and each share’s enabled state on this device. Editing or replacing a shared file requires a new link.

The **Quick guide** walks through sharing on the same network, sharing with a friend online, or sending an ordinary internet link. Shares shows who can use the selected address before you copy it. An internet address still needs a successful test from another network.

PeerPort checks GitHub for a newer release at startup. **Update now** downloads and verifies the appropriate Windows build, then restarts PeerPort. An update interrupts active transfers when the app closes. Manage automatic checks or run one manually under **Settings → Application**.

## Connections

Open **Connections** to see direct downloads and uploads from Peer Groups, Friends, or Peer Transfer. A peer upload uses one row even if the recipient’s download manager requests several ranges. Select **Terminate** to disconnect that peer.

Open **Connections** to see each active request, its client IP, byte range, and bytes sent. Use **Terminate** to close the selected connection. A download manager can reconnect automatically while the link is valid. Use **Revoke link** from the share’s details to invalidate that link and end all its active requests.

Select a file in **Shares** and use **Disable link** to stop its downloads. **Enable link** restores access over the same URL. The selected address and port must still be reachable. Temporary test and demo shares last for the current session.

## Sharing outside your local network

### Private network with Tailscale

1. Install and sign in to Tailscale on both devices. Put them on the same tailnet or use Tailscale’s device-sharing feature to give the recipient access to the sender’s computer. [Tailscale downloads](https://tailscale.com/download) · [Share a device](https://tailscale.com/kb/1084/sharing)
2. On the sender, open **Settings → Use Tailscale address**, then copy a fresh link from **Shares**. The recipient can paste it into IDM or a browser. They only need PeerPort if you choose the separate **Peer Transfer** mode.
3. Keep Tailscale connected on both devices and PeerPort open on the sender. If the devices can see each other in Tailscale but the link fails, check whether the sender’s firewall or tailnet policy allows the PeerPort download port.

Tailscale tries a direct connection first and can fall back to an encrypted relay. Run `tailscale ping <sender-Tailscale-IP>` on the receiver to check the path. A relayed connection can be slower. [Tailscale connection types](https://tailscale.com/kb/1257/connection-types)

For another private VPN, enter the sender’s reachable VPN address and PeerPort download port under **Settings → Download address**, then copy a fresh link.

### Direct download links

In **Settings**, use the option that fits the sender’s network. Each option gives recipients a regular HTTP or HTTPS link for IDM, AB Download Manager, or a browser.

- **Enable automatic access.** PeerPort tries UPnP, PCP, and NAT-PMP to request a temporary TCP port. It renews the lease while running and requests removal when you disable the option or close the app. Expand **Router checks** to see the response for each protocol attempted.
- **Copy IPv6 test link.** PeerPort checks a small download locally and asks compatible routers for a temporary UPnP IPv6 firewall rule. Try the copied link from another network before selecting **Use IPv6 address** for regular share links. This keeps the current download address selected while you test. The recipient needs working IPv6, and incoming TCP must be allowed on the sender.
- **Detect & use IPv4.** If you already forwarded the port, keep the shown external TCP port or enter the one you used. PeerPort looks up the public IPv4 through IPify and immediately uses it in the links. IPify receives an address lookup. The file travels directly from the sender. Run detection again if your public address changes.

Use **Copy test link** to check reachability from a phone with Wi‑Fi off. It shares a small text file and records the result in **Activity**. Then copy a fresh file link. If the sender is behind carrier-grade NAT and both IPv4 and IPv6 are unreachable from outside, a plain direct link needs the ISP or network administrator to provide a reachable route.

If you have another reachable address, enter it under **Settings → Custom address and private networks** or pass `--public-url` when starting the source app. Keep the dashboard local. Plain HTTP is unencrypted. HTTPS requires a certificate trusted by recipients that matches the address in the link.

```sh
python3 peerport.py --cert certificate.pem --key private-key.pem --public-url https://files.example.com:8765
```

Run `python3 peerport.py --help` for listener and port options. Run with `--demo` to explore the dashboard with three temporary files.

### Two-device peer transfer

Open **Peer Transfer** and choose **Send a file** or **Receive a file**. If the recipient gave you a receive link, paste it when sending. PeerPort recognizes the link and uses Reverse Transfer, which requires an address the sender can reach. The recipient approves the offer and saves locally.

To send without a receive link, choose a file and create a **one-time invite**. The recipient opens it in Peer Transfer. Tor exchanges pairing information and WebRTC moves the file directly. Each person chooses whether to use STUN. The recipient can save directly or use the local IDM or AB Download Manager link. The invite is valid for one receiving device and must be opened within 24 hours. Closing the invite or quitting PeerPort clears the temporary connection.

If Tor is blocked or a direct file connection fails, use **Manual pairing codes** or try a receive link when the recipient has a reachable address. Choose the fallback on the Peer Transfer page.


1. Open **Peer Transfer → Manual pairing codes** on both devices. Try this when neither device has a reachable address. The default **Automatic** tries direct device addresses first. If this fails, **Retry with STUN** lists the configured providers and asks for permission on each device. **Always skip STUN** never contacts a provider. **Ask about STUN first** suits networks where a previous transfer needed it. A STUN provider sees the public address, port, and timing and may retain logs. It receives no invite, filename or file data.
2. The sender selects a shared file, creates an **offer**, and sends that code to the receiver through their usual chat. The receiver pastes it, creates an **answer**, and sends the answer back.
3. The sender pastes the answer and selects **Connect**. The receiver chooses **Choose where to save** or **Use a download manager**. WebRTC carries the file directly and encrypts it in transit.

This mode can work through some NATs without a router rule. The pairing status shows how many direct candidates were gathered and whether STUN found public candidates. If pairing fails, use **Retry pairing** and exchange fresh codes. Restrictive NATs and firewalls can still prevent a direct route. To use IDM or AB Download Manager, copy the **Local download link** into the manager on the receiving computer. That link supports parallel ranges and resume while the pair is connected. Keep both PeerPort windows open. If the pair disconnects, pair again to get a fresh link.

### Friends

1. Both people open **Friends** in PeerPort 1.2 or later. One chooses **Add friend**, enters both display names, and reviews the reconnection route and transfer method. Send the one-time friend code privately. The other person chooses **Enter friend code**, sets their own name and confirms the connection choices.
2. Add a file in **Shares**, then open the friend and turn that file on under **Share with this friend**. Their **From your friend** list updates while both apps are online. **Download → Use a download manager** produces a local link for AB Download Manager or IDM on the receiving device. The two apps remember the connection and file access after restart.
3. Choose **Invite to group** to offer a group you host. The friend reviews the invite and chooses whether to join. Pending invites survive the sender restarting and can be revoked from the group. Removing a friend ends file access through that connection and revokes unused group invites sent through it.

Each friend connection has two device memberships. Share one code per person. A direct address works on a shared LAN or with an existing reachable internet address. A Tor onion address lets the two apps reconnect without forwarding a port. STUN is a separate per-device choice for finding a direct file path. Both apps must be open and their networks must allow a direct transfer.

### Groups

1. Open **Peer Groups → Create group**. If you have configured a public download address or explicitly selected Tailscale, PeerPort selects **Use a reachable address**. Otherwise it selects **Connect through Tor**. Review the route, choose **Continue**, and confirm your device’s transfer method. Both choices work without an account or paid service. With a reachable address you can also configure a trusted backup.
2. Open **Invites** and select **Invite member** for each friend. Give each person their own private invite. If you configured a backup, use **Invite backup host** for that person. The backup has the same group hosting access as the primary. Each person opens **Join group**, pastes their invite, and chooses a display name. The primary host must be reachable to redeem a new code. In **Invites**, the primary host can revoke an unused code. Each new invite is tied to the first device that redeems it. Old invites remain compatible but are outside the new invite list.
3. Under **Your files**, switch on a file to share it with the whole group, including future members. Use the gear to give access to selected people or exclude someone from a whole-group share. Turning off a whole-group share clears the group’s access to that file. Members with access can find the file under **Shared with you** while you’re online. Regular download links are managed in **Shares**.
4. Select **Download** to pair automatically and then choose a save location or use the local AB Download Manager or IDM link. Members can join multiple groups. PeerPort remembers memberships and access across restarts.

**Group setup and downloads have independent routes.** A regular forwarded share link goes directly to the host's TCP port without using Tor or STUN. A saved onion group reconnects through Tor while PeerPort is open, even if you also use forwarded links. Starting a group download uses the transfer method saved on each device to find a direct WebRTC path between the file owner and recipient. Neither the group host nor Tor relays file contents. Forwarding a group host's HTTP port alone does not establish a WebRTC route between members.

**Transfer method.** When you create or join a group, **Use STUN first** is recommended. Confirming allows the listed providers to help find a direct route each time you send or receive a file in that group. Joining or reconnecting alone does not contact them. **Ask when needed** tries device addresses first and asks before contacting a provider. **Never use STUN** skips STUN on your device, even if another member requests it. Each member controls their own choice. Select **Peer Groups → Settings → Transfer method** to change the method or providers for future pairings. Groups saved before 1.2.0 keep using your Peer Transfer settings until you choose a method for them.

**What the group host sees.** The invite preview lists each group host before PeerPort contacts it. Hosts receive display names, membership identifiers, presence, permitted file names and sizes, access lists, and pairing addresses. Hosts can retain that information. Members see each other's network addresses when making a direct connection. Keep invites private.

**Tor groups.** The bundled component connects outbound to Tor. Your network can see Tor use, and the entry relay sees your IP and connection timing. Group messages travel encrypted to the onion service. The service accepts group messages only. PeerPort keeps the onion identity next to its settings so invites survive restarts. Groups hosted on the same device share this address. The first connection can take time while Tor connects and publishes the address. On the hosting device, **Group reachable through Tor** means a signed check or a member request completed over the onion route. A Tor percentage describes the network connection on the device displaying it. Members can keep an existing group selected while it reconnects. If Tor is blocked, PeerPort retries the saved route. You can switch explicitly to a reachable address or use **Peer Transfer → Manual pairing codes** for an individual transfer.

**Address-based groups.** Each configured host sees your connecting IP. Hostnames may reach your DNS resolver. Plain HTTP exposes group metadata on the network. A verified HTTPS endpoint encrypts that traffic. To check a forwarded address, open **Settings → Copy test link** on a phone with Wi-Fi off. Direct group setup uses neither Tor nor STUN.

If the primary already created a group with the old address, select **Change address** in that group’s **Settings** and save the tested address. Members who already joined can enter the new address using the same button. PeerPort verifies the new address against the saved group before reconnecting. Send a fresh invite to anyone who hasn’t joined.

PeerPort reconnects automatically to the primary or the configured backup whenever either is reachable. If both hosts go offline, already connected downloads can continue. Keep at least one host reachable to start new downloads. A host address should remain stable, for example through a DNS name. If the peer connection itself drops, select the group file again to create a fresh local download link. A restrictive network can still prevent WebRTC from establishing a direct connection.

### Reverse transfer

Both people open **Peer Transfer → Reverse transfer**. Use this when the recipient has an address the sender can reach. On the internet, try **Enable automatic access** or **Use IPv6 address** on the recipient’s computer. A working forwarded address also works. The sender connects outbound.

1. The recipient selects **Create receive invite** and sends the invite URL to the sender. It is single-use and expires after ten minutes while waiting for approval.
2. The sender selects an enabled share, pastes the invite, and selects **Send offer**.
3. The recipient reviews the file name and size, selects **Approve and save**, and chooses a new destination file. PeerPort saves the file directly on their drive and commits it after the full transfer completes.

If the connection drops, leave both apps open and select **Resume send**. PeerPort continues from the recipient’s saved offset. **Cancel receive** removes the partial file. Reverse transfer uses the recipient’s HTTP or HTTPS setup and saves in PeerPort. Choose a regular download link to use IDM or AB Download Manager.

## Build the Windows executable

With Python 3.11+ and Go 1.26+ installed, run `python3 packaging/build_windows.py`. The build verifies the pinned hashes of the official embeddable Python archive and Tor Expert Bundle. Tor runs as a separate process only when needed for a selected onion group. The bundled daemon and license notices come from the [Tor Project release](https://dist.torproject.org/torbrowser/16.0.3/). The upstream [Tor source](https://gitlab.torproject.org/tpo/core/tor/-/tree/tor-0.4.9.17) and [reproducible build configuration](https://gitlab.torproject.org/tpo/applications/tor-browser-build/-/tree/tbb-16.0.3-build1) are available. The Windows launcher installs the bundled Python runtime in PeerPort’s per-user cache at a stable path, so Windows Firewall can remember its decision between launches. `PeerPort.exe --help` lists the same options as the source version. Use `PeerPort.exe --licenses` to read the bundled runtime licenses.
