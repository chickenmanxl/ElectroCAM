# One ElectroCAM host for the workshop

## Ubuntu VM and LAN access

From the checkout on the VM, update the code and start the service.

```bash
git pull --ff-only
docker compose up --build -d --wait
docker compose ps
hostname -I
```

Choose the VM's LAN address from the last command, ignoring the Docker bridge. For example, a VM at 192.168.1.50 is available at [http://192.168.1.50:8080](http://192.168.1.50:8080). Test from another machine with `curl http://192.168.1.50:8080/health`. The expected response is `{"ok":true}`. No SSH tunnel is needed.

Compose publishes port 8080 on all IPv4 interfaces by default. This includes a public interface if the VM has one. Use a trusted private network and restrict the port to your LAN or connector at the network or Proxmox firewall. Avoid router port forwarding. [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/) can [bypass UFW rules](https://docs.docker.com/engine/network/packet-filtering-firewalls/#docker-and-ufw).

To choose a specific address and port, create or edit `.env` next to `compose.yaml`. Use your VM's actual static address or DHCP reservation. The [example file](../.env.example) lists all options.

```dotenv
ELECTROCAM_BIND=192.168.1.50
ELECTROCAM_PORT=8080
ELECTROCAM_TIMEOUT_SECONDS=1800
```

Run `docker compose up -d --wait` after editing. The container still listens on 8080 internally. Bind to `127.0.0.1` to restrict the published endpoint to the VM itself.

### Twingate and access control

Create a [Twingate Resource](https://www.twingate.com/docs/resources) for the VM's LAN IP in a Remote Network whose Connector can reach the VM. Limit the resource to TCP on the published port, assign the appropriate group and open the same LAN URL with the Twingate client connected. Twingate access rules do not prevent direct access by other machines already on the LAN.

Everyone with access shares one workspace, including the ability to change or delete saved work. Authentication is off by default. Set `ELECTROCAM_PASSWORD` in `.env` to enable HTTP Basic authentication for the user `electrocam`. The health endpoint remains public. Use HTTPS for credentials. Keep `.env` private. This is a shared password, without separate user accounts. Only accept trusted CAD files.

### Reverse proxy later

For a proxy on the same VM, change the bind address to `127.0.0.1`, recreate the service, and route the proxy to `http://127.0.0.1:8080`. In a separate container on the same Compose network use `http://electrocam:8080`. For a proxy on a different VM keep the private bind and restrict inbound access to that proxy.

This Nginx location fits inside an existing HTTPS server block on the same VM.

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 32m;
    proxy_buffering off;
    proxy_read_timeout 1900s;
}
```

The UI uses relative URLs. For a subpath such as `/cam/` keep the trailing slash on both the location and the upstream URL so Nginx strips the prefix. Preserve streamed responses and allow long idle intervals if increasing the solver timeout. Configure TLS and access controls at the proxy.

## Save work

Open **Projects** in the header. Saving is explicit. Changes in an unsaved tab disappear on reload.

- **Projects** stores the original uploaded workpiece, tool, mask and sleeve, source program, editor controls, process values and Klipper configuration. Select **Include simulation, playback and exports** after a complete run to reopen results without solving again. This is on by default when a completed run is available. A draft can be saved without results. The 32 MiB upload limit applies to the inputs together.
- **Settings** stores a named setup independently of the CAD and program. Apply a setup to any project or select **Use on startup for this host** to load it in new sessions. Only one startup setup is active. The startup example always uses centerline input and its original power and Z conventions. Manually applying a settings profile also restores the import options. Verify the origin, start position, travel limits, tool and path reference.
- **Calibrations** stores coupon measurements, derived parameters and process settings. Applying one updates the current process, gap values, active diameter and slot width. It leaves the path side, source, start, voxel pitch, machine settings and models alone. Save the resulting project or startup setup to retain these values automatically.
- **Update** replaces the opened item after confirmation. Enter a new name and use **Save a copy** to keep the original. Another browser's newer edit blocks a stale update. Saved projects are snapshots. Updating a profile will not silently alter an existing project.
- All restored jobs start in **Motion only**. Output names, delays, limits, translations and macro names are retained. Explicitly reselect powered output after checking the machine state. Applying a profile or editing a simulation input invalidates playback and exports until another successful run.

## Record a calibration

1. Run a straight single-pass coupon with a centered round tip. Use the same material, tool, insulation, electrolyte, flow, temperature, gap, feed and electrical settings you intend to reuse. Simulate the matching coupon if fitting efficiency from mass.
2. Open **Process → Calibration profiles** or **Projects → Calibrations**. Enter a name and the active diameter. Measure the slot at the same depth at several points away from the ends. Enter the widths separated by commas or newlines, or import a CSV. Add notes for conditions and tool identity.
3. Review the calculated mean width and radial overcut. Choose **Save calibration**. Click **Readings** to review the stored measurements or **Apply** to transfer them to the current setup. Choose the appropriate edge side in G-code to use the offset. Applying a profile leaves the centerline option available.
4. For new jobs, apply the profile again or save the calibrated setup as your startup settings. No measurement re-entry is required.

The **CSV template** uses these column names. This example uses a 1.90 mm active tip.

```csv
tip_diameter_mm,slot_width_mm,mass_loss_mg
1.90,2.18,
1.90,2.21,
1.90,2.21,
```

`slot_width_mm` is required in a headed CSV. The other two columns are optional. A plain list of widths also works. Use decimal points and one coupon per file. The example averages to 2.20 mm and gives (2.20 − 1.90) / 2 = 0.15 mm radial overcut. Variable XY compensation uses that value as its starting estimate.

**Optional mass fit.** Use the total mass lost by the cleaned, dry coupon in mg for the complete simulated job. Enter it once, or repeat the same total on every row. Predicted mass in mg equals simulated volume removed in mm³ times density in g/cm³. Estimated efficiency equals the original efficiency times measured mass divided by predicted mass. This is a first-order fit assuming the same effective charge. Current distribution and feed can change on re-simulation. Values outside (0, 1] are rejected. Rerun and validate against a separate coupon. Width alone does not identify efficiency, conductivity or polarization resistance. No instrument connection or automatic physical measurement is assumed.

## Where the data lives

Docker uses the named volume `electrocam-data` mounted at `/var/lib/electrocam`. The non-root application owns the `store` subdirectory. A native run defaults to `~/.electrocam`. Set `ELECTROCAM_DATA_DIR` to change it. Use the same Compose project name and directory when upgrading. A different project name can create an empty volume.

The SQLite database holds the profiles, uploaded files and compressed result streams. Completed runs not linked to a saved project are eligible for cleanup after 24 hours at startup or on the next write. SQLite reuses freed space. Large meshes and long runs can require considerable disk space. Saved runs remain until their last project reference is removed. **Do not use `docker compose down -v` or prune this volume if you want to keep your projects.** Ordinary `docker compose down`, restarts and rebuilds preserve it.

For a consistent backup, stop the application briefly and copy the entire store folder. Use a new directory for each backup.

```bash
backup="electrocam-backup-$(date +%Y%m%d-%H%M%S)"
mkdir "$backup"
docker compose stop electrocam
docker compose cp electrocam:/var/lib/electrocam/store/. "$backup/"
docker compose start electrocam
```

Keep backups outside the Git checkout or move them to separate storage. To restore, stop the service, back up the current store first, restore the saved folder contents to the same location and ensure the database is writable by container UID/GID 65534. Start the service and check **Projects**.
