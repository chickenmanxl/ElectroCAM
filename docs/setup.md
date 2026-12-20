# Set up ElectroCAM on an Ubuntu VM

This walkthrough takes you from an empty Ubuntu Server VM to a simulation you can reopen from your Windows PC. The VM runs the solver and stores projects. Your browser draws the 3D view. You can finish the entire setup with the machining hardware disconnected.

| Starting point | Go to |
| --- | --- |
| New Proxmox VM | [Prepare the VM](#1-prepare-the-vm) |
| Ubuntu already runs Docker Compose | [Get ElectroCAM](#3-get-electrocam) |
| ElectroCAM is already installed | [Update an installation](#update-an-installation) |
| The web page already opens | [Run a first job](#6-run-a-first-job) |
| Running larger jobs | [Thread counts, status and resource limits](performance.md) |
| The page will not open | [Troubleshooting](#troubleshooting) |

Run the shell commands **inside the Ubuntu guest** as your normal user with sudo access. The guide uses `sudo` for Docker and your regular account for Git and configuration files. Use the same Docker context that created your existing installation if you already have one.

## 1. Prepare the VM

For a new Proxmox installation, create a VM, attach an **Ubuntu Server 24.04 LTS amd64** ISO, and connect its virtual NIC to the bridge or VLAN that reaches your workshop LAN. Install Ubuntu and enable OpenSSH during installation if you want to manage it remotely. Finish the installation and boot from the virtual disk.

| Resource | Suggested starting allocation |
| --- | --- |
| CPU | Start with 4 vCPUs. The Docker image parallelizes field solves using OpenMP. |
| RAM | 6–8 GiB for the guest. The supplied Compose service has a 3 GiB memory limit. |
| Disk | 32 GiB on SSD to start. Allow more for CAD files, saved simulations and backups. |
| Network | A stable LAN address, preferably a DHCP reservation for the VM's MAC address. |

These are starting estimates for a dedicated guest. The app processes one job at a time. There is no OpenFOAM, MPI, GPU passthrough or desktop installation step. Adding VM memory alone leaves the container memory limit and the software's voxel limits unchanged.

Check the guest before installing anything.

```bash
cat /etc/os-release
dpkg --print-architecture
ip -br -4 address
ip route show default
free -h
df -h /
```

Look for `amd64` and the IPv4 address on the interface named in the default route. For example, if the route uses `ens18` and that interface shows `192.168.1.50/24`, use **192.168.1.50** throughout the guide. Ignore `lo`, `docker0` and container bridges. Use the guest's address even when the Proxmox management interface uses a different IP.

## 2. Install Docker Engine and Compose

If `sudo docker version` shows a server and `sudo docker compose version` works, skip to step 3. The following commands target a clean Ubuntu installation. If it already hosts containers or has packages such as `docker.io` or `podman-docker`, review [Docker's Ubuntu installation guide](https://docs.docker.com/engine/install/ubuntu/) before changing packages.

Install the repository key and configure Ubuntu's package manager. Paste the whole block, including the final `EOF` line.

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git nano
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl --fail --silent --show-error --location \
  https://download.docker.com/linux/ubuntu/gpg \
  --output /etc/apt/keyrings/docker.asc
sudo chmod 0644 /etc/apt/keyrings/docker.asc
. /etc/os-release
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $VERSION_CODENAME
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

Install the engine and plugins. Check that Docker can pull and start a container.

```bash
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker compose version
sudo docker run --rm hello-world
```

Continue once Docker prints **Hello from Docker!**. Use `docker compose` with a space. The commands below use sudo so you can leave [Docker group membership](https://docs.docker.com/engine/install/linux-postinstall/) unchanged.

## 3. Get ElectroCAM

If you skipped step 2, install Git, curl and an editor with `sudo apt-get install -y git curl nano` if needed.

```bash
cd "$HOME"
git clone https://github.com/chickenmanxl/ElectroCAM.git
cd ElectroCAM
cp -n .env.example .env
chmod 600 .env
nano .env
```

The first build needs internet access for the base image, system packages and Python libraries. Docker handles those dependencies.

## 4. Configure access before starting

Set the bind address to the **actual LAN IP assigned to your VM**. This example uses a trusted private LAN and TCP port 8080.

```dotenv
ELECTROCAM_BIND=192.168.1.50
ELECTROCAM_PORT=8080
ELECTROCAM_PASSWORD=
ELECTROCAM_TIMEOUT_SECONDS=1800
```

In nano, save with **Ctrl+O**, **Enter**, then exit with **Ctrl+X**. Keep `.env` private. Git ignores it.

| Setting | How to choose |
| --- | --- |
| `ELECTROCAM_BIND` | A VM address publishes on that address. The supplied default `0.0.0.0` publishes on all IPv4 interfaces. Use `127.0.0.1` for a proxy on the same VM or an SSH tunnel. |
| `ELECTROCAM_PORT` | Change to an unused host port such as `8090` if 8080 is occupied. Use that port in the browser, firewall and Twingate. The container still uses 8080 internally. |
| `ELECTROCAM_PASSWORD` | Empty allows anyone with network access to change shared limits and read, change or delete all projects. A nonempty value enables a shared HTTP Basic login with username `electrocam`. Use HTTPS for credentials. |
| `ELECTROCAM_TIMEOUT_SECONDS` | Time available for each job. Both passes of a compensated simulation share this budget. For two hours use `7200`. |

For the first run, leave **Field solver threads** on **Auto**. The container uses up to four threads by default. Use **Settings** in the top bar to see available CPUs and RAM, then adjust the shared simulation limits. The app stores overrides in the project database. Use **Restore defaults → Save limits** to return to the installation values. Open **Status** alongside **3D preview** to check CPU, memory and cell budgets. See [performance tuning](performance.md) for the benchmark and optional `.env` overrides.

**Restrict access before publishing.** Allow the chosen TCP port from trusted LAN clients and the Twingate Connector at the Proxmox or network firewall. Preserve your SSH access. Docker's port forwarding can [bypass UFW](https://docs.docker.com/engine/network/packet-filtering-firewalls/#docker-and-ufw). Avoid router port forwarding and public internet exposure. If the LAN is shared with untrusted clients, start with loopback and set up protected access first.

## 5. Start the service and verify access

From the checkout, validate the configuration without printing the password, then build and start.

```bash
cd "$HOME/ElectroCAM"
sudo docker compose config --quiet
sudo docker compose up --build -d --wait
sudo docker compose ps
```

Look for **healthy** and a port mapping such as `192.168.1.50:8080->8080/tcp`. The first build can take several minutes. Compose uses `restart: unless-stopped` so a running service comes back after a VM reboot when Docker starts.

Test in order, replacing the example IP and port. If you bound to the LAN IP only, a request to `127.0.0.1` on the guest can fail even when the service is healthy.

1. **On the VM** run `curl -fsS http://192.168.1.50:8080/health`. Expect `{"ok":true}`. This endpoint is public even with a password.
2. **On the Windows PC** run `Test-NetConnection 192.168.1.50 -Port 8080` in PowerShell. Look for `TcpTestSucceeded : True`.
3. **In the PC browser** open [http://192.168.1.50:8080](http://192.168.1.50:8080). The main screen should show **Preview ready** with the sample stock and cathode.
4. **For remote access** follow [Twingate and access control](host.md#twingate-and-access-control). Give the Connector a route to the same VM IP and port, assign the Resource to your group, and test the same URL from outside the LAN with Twingate connected. A [reverse proxy](host.md#reverse-proxy-later) can be added later.

## 6. Run a first job

This short software check exercises voxelization, the field solve, material removal, export and storage. It uses the included geometry. **Keep the example off the machine.**

1. Select **Load example** if you changed any inputs. Keep the default tool start and voxel pitch.
2. In **Process**, choose **Local jet + film**. In **G-code**, leave the source format on **Milling CAM** and the path reference on **Tool center**.
3. Replace the G-code editor contents with this short move.

   ```gcode
   G21 G90 G94
   G1 X-3.25 F10
   ```

4. Click **Update preview**, then **Run simulation**. Wait for **Simulation complete**. With the default example settings, this test removed about **0.065 mm³** in simulation. Look for a positive value and an enabled playback slider. Check that **Export → Final mesh** downloads an STL.
5. Open **Projects**, name the job `First coupon`, leave **Include simulation, playback and exports** checked and select **Save project**. Wait for confirmation.
6. Reload the page and choose **Projects → First coupon → Open**. The status should read **Saved simulation**. Scrub the timeline to verify playback. The starting example on page load is normal. Saved projects open from the list.

For a stronger persistence check, wait for all jobs to finish, run `sudo docker compose up -d --force-recreate --wait` and repeat step 6. This replaces the container while keeping its named volume.

## 7. Set up your own work

| Goal | Next step |
| --- | --- |
| Use 0.1 mm voxels on larger parts | Start with the [moving-window example](process.md#a-first-high-resolution-run). Check both solve and export cell counts. |
| Import a Fusion toolpath | Follow [milling CAM to Klipper](klipper.md). Match stock coordinates, tool datum, units, work zero and start position. |
| Reuse a measured coupon | [Enter readings or import a CSV](host.md#record-a-calibration). Apply the calibration, then save the setup under **Projects → Settings**. |
| Adjust the wall and floor | Review [variable overcut and automatic Z](klipper.md#variable-overcut-and-automatic-z) before changing the meaning of posted Z. |
| Configure the ECM and pump outputs | Start with [motion-only export](klipper.md#3-map-to-klipper-and-export) and read [two switched fan headers](klipper.md#two-switched-fan-headers). ElectroCAM downloads files and has no live machine connection. |

## Update an installation

Save open work, wait for active runs to finish and [back up the database](host.md#back-up-the-workspace) if the existing version supports saved projects. Use your existing checkout and Compose project name. Keep your current `.env`. If upgrading an older loopback-only install, create a missing `.env` from `.env.example` after pulling and review [network settings](#4-configure-access-before-starting) before the first rebuild.

```bash
cd "$HOME/ElectroCAM"
git status --short
git pull --ff-only
cp -n .env.example .env
chmod 600 .env
nano .env
```

Confirm the bind address and port in the editor, save and exit. Then rebuild.

```bash
sudo docker compose config --quiet
sudo docker compose up --build -d --wait
sudo docker compose ps
```

Recheck `/health` and reopen a saved project. For a change to `.env` alone, `sudo docker compose up -d --wait` applies the new values. To pause the service, use `sudo docker compose stop`. To resume, use `sudo docker compose start`.

**Keep the volume.** Ordinary container replacement and `docker compose down` preserve it. The `-v` option on `down` removes the named volume and its saved work.

## Troubleshooting

Run these from the checkout. Press **Ctrl+C** to stop following the logs. The service stays up.

```bash
sudo docker compose ps -a
sudo docker compose logs --tail=100 electrocam
sudo docker stats --no-stream
df -h /
```

| Symptom | What to check |
| --- | --- |
| Cannot connect to the Docker daemon | Check `sudo systemctl status docker`. Use `sudo docker compose version` to verify the Compose plugin. |
| Address already in use | Check `sudo ss -ltnp` and `sudo docker ps`. Change the host port in `.env` and run Compose up again. |
| Cannot assign requested address | Compare `ELECTROCAM_BIND` with `ip -br -4 address`. A DHCP change can leave an old bind address in the file. |
| Healthy locally, Windows test fails | Check the published address in `compose ps`, guest bridge, VLAN and firewall rules. A loopback-only binding cannot serve direct LAN clients. |
| Works on LAN, fails remotely | Test the health URL from the Connector's network. Verify the Resource address, port and group assignment. |
| Proxy returns 413 or progress stalls | Check [proxy body size and response buffering](host.md#reverse-proxy-later). The app accepts at most 32 MiB per input request. |
| Job times out or worker exits | Check logs and memory. Try a shorter path or coarser grid, then a moving window. Increasing the timeout changes only the time budget. |
| Projects appear missing | Check `sudo docker compose ls -a` and `sudo docker volume ls` for the original project. A renamed directory can select a different volume. Keep both volumes until you locate the data. |
| Disk full or database read-only | Check free space and the volume mount. The container writes to `/var/lib/electrocam/store` as UID/GID 65534. See [storage and recovery](host.md#where-the-data-lives). |
