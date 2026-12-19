# One ElectroCAM host for the workshop

## Ubuntu VM and LAN access

Use the **[Ubuntu VM setup guide](setup.md)** for a fresh installation, including [bind address and port settings](setup.md#4-configure-access-before-starting) and [connection checks](setup.md#5-start-the-service-and-verify-access). For an existing host, see [updates](setup.md#update-an-installation) or [troubleshooting](setup.md#troubleshooting).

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

## Back up the workspace

Save open projects first. In the checkout on the Ubuntu VM, run the entire block below. It uses [SQLite's online backup](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup) to copy the live database, checks the copy, and writes it under your home directory. Allow space for a temporary database copy on the Docker volume and a second copy at the destination.

```bash
(
  set -eu
  umask 077
  backup=$(mktemp -d "$HOME/electrocam-backup-XXXXXXXX")
  sudo docker compose exec -T electrocam python -c '
import os, pathlib, shutil, sqlite3, sys, tempfile
root = pathlib.Path(os.environ["ELECTROCAM_DATA_DIR"])
source = root / "electrocam.sqlite3"
with tempfile.TemporaryDirectory(dir=root) as folder:
    snapshot = pathlib.Path(folder) / source.name
    src = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(snapshot)
    src.backup(dst)
    if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise SystemExit("Backup failed integrity check")
    src.close()
    dst.close()
    with snapshot.open("rb") as data:
        shutil.copyfileobj(data, sys.stdout.buffer)
' > "$backup/partial"
  test -s "$backup/partial"
  mv "$backup/partial" "$backup/electrocam.sqlite3"
  git rev-parse HEAD > "$backup/revision.txt"
  echo "Backup saved in $backup"
)
```

Wait for the printed backup location. Copy that directory off the VM. Keep a separate protected copy of `.env` for network and login settings. The database contains your models, programs, profiles and any results saved with a project. A file named `partial` is incomplete.

## Restore to an empty volume

For a replacement VM follow [setup steps 1–4](setup.md#1-prepare-the-vm) and stop **before the first startup**. Work from the new checkout. Use the same code revision recorded in `revision.txt` when possible. Set the bind IP for the new VM.

Copy your backup directory onto the VM. Replace the example path below. This uses a one-off container to load the backup as the application user. It checks the database and refuses to replace an existing database.

```bash
backup="$HOME/electrocam-backup-XXXXXXXX"
sudo docker compose run --rm --no-deps -T --build electrocam python -c '
import os, pathlib, shutil, sqlite3, sys, tempfile
root = pathlib.Path(os.environ["ELECTROCAM_DATA_DIR"])
target = root / "electrocam.sqlite3"
if target.exists():
    raise SystemExit("This volume already contains a database. Choose an empty volume.")
with tempfile.TemporaryDirectory(dir=root) as folder:
    snapshot = pathlib.Path(folder) / target.name
    with snapshot.open("wb") as out:
        shutil.copyfileobj(sys.stdin.buffer, out)
    db = sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise SystemExit("Backup failed integrity check")
    for table in ("records", "uploads", "runs"):
        db.execute("SELECT 1 FROM " + table + " LIMIT 1")
    db.close()
    os.link(snapshot, target)
    print("Database restored")
' < "$backup/electrocam.sqlite3"
```

Only after **Database restored** appears, continue with [step 5](setup.md#5-start-the-service-and-verify-access). Open **Projects** and verify a known job, a saved profile and playback. Keep the original backup until the restored data has been checked.

If an instance is already running on this VM, leave it intact. For a separate recovery test, use a fresh checkout directory with a different [Compose project name](https://docs.docker.com/compose/how-tos/project-name/), such as `ElectroCAM-Recovery`, and set a different host port in its `.env`. Use that same recovery directory for every command.
