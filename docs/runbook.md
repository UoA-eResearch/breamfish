# Runbook

How the site is deployed and what to do when something looks wrong. Server configuration is not in this repo: it lives in a private Puppet control repo, in `site::profile::breamfish` (the app) and `site::profile::breamfish_web` (nginx and the certificate).

## How a change reaches the site

1. Merge to `main`.
2. CI tests, builds the frontend and pushes the result to the `release` branch (source, a hash-pinned `requirements.txt`, `web/dist`, and `SOURCE_COMMIT`).
3. The server's Puppet agent runs every 30 minutes. It moves the checkout at `/srv/breamfish/app` to the head of `release`, installs any changed dependencies into `/srv/breamfish/venv`, and starts a refresh.

To deploy immediately, run the agent on the server:

```bash
sudo puppet agent --test
```

To see what is deployed:

```bash
cat /srv/breamfish/app/SOURCE_COMMIT
```

To roll back, pin `site::profile::breamfish::revision` to an earlier commit of the `release` branch in the node's Hiera file, or revert on `main` and let CI publish again.

## On the server

| Thing | Where |
|---|---|
| App checkout (release branch) | `/srv/breamfish/app` |
| Python environment | `/srv/breamfish/venv` |
| Pipeline cache and output | `/var/lib/breamfish/cache`, `/var/lib/breamfish/published` |
| Aerial photo archive (once set up) | `/var/lib/breamfish/aerial` |
| Settings and keys | `/etc/breamfish/env` (written by Puppet from eyaml) |
| Units | `breamfish-refresh.service`, `breamfish-refresh.timer` |
| Web server | nginx; vhosts under `/etc/nginx/sites-available/` |
| Certificate | `/etc/letsencrypt/live/<hostname>/`, renewed by `certbot.timer` |

Everything in that table is managed by Puppet. A change made by hand is undone at the next agent run, so change the Puppet code instead.

## Checks

```bash
systemctl list-timers 'breamfish*' certbot.timer     # when things next run
journalctl -u breamfish-refresh.service -n 30         # last pipeline runs
sudo systemctl start breamfish-refresh.service        # run the pipeline now
curl -s https://breamfishing.sonka.cloud.edu.au/data/status.json
sudo certbot certificates                             # certificate and expiry
sudo nginx -t                                         # config test
```

From anywhere:

```bash
curl -sI https://breamfishing.sonka.cloud.edu.au | head -1
echo | openssl s_client -connect breamfishing.sonka.cloud.edu.au:443 2>/dev/null | openssl x509 -noout -issuer -enddate
```

## When something is wrong

**The freshness badge says "out of date".** The pipeline has not published for over two hours. Check the journal for `breamfish-refresh.service`. A single source being down does not cause this: the pipeline reuses a cached copy for up to 12 hours and marks the source as stale in `status.json`.

**A source is marked stale.** Usually the upstream service is briefly down. Nothing to do unless it lasts; the About panel shows which source.

**The site is down but the server is up.** `sudo nginx -t`, then `systemctl status nginx`. Then run the Puppet agent, which restores managed files.

**The certificate is close to expiry.** `sudo certbot renew --dry-run` shows why renewal is failing. Renewal needs port 80 open from the internet.

**A deploy did not arrive.** Check that CI passed and that `release` moved, then run the agent with `--test` and read its output. The dependency install is hash-checked and will refuse a wheel that does not match `requirements.txt`.

## The fine wind forecast (on trial)

A 1 km wind forecast is run once a day on a separate cluster and published to a public object-store address. The pipeline fetches it only when `/etc/breamfish/env` holds `BREAMFISH_FINE_WIND_URL`, which Puppet writes from `site::profile::breamfish::fine_wind_url` in the node's Hiera file. Remove that key and the pipeline stops looking.

- It is published as `/data/wind_fine.json`, and listed in `status.json` with `"optional": true`. Its being down never marks the site as stale.
- The map draws it for every hour it covers, with a note that it is on trial. `?fine=0` hides it in that browser, `?fine=1` shows it again.
- A run made more than 36 hours ago is not published, however recently it was fetched: that means the cluster has stopped.
- The cluster's own state: `curl -s <the address, with wind/status.json in place of wind/latest.json>`. Its configuration and runbook are not in this repo.

## Boats in 3 m pictures (on trial)

A job on the same cluster counts boats in a few days of PlanetScope pictures each month and publishes the count to a public object-store address ([boats.md](boats.md), "The monthly job"). The pipeline fetches it only when `/etc/breamfish/env` holds `BREAMFISH_PLANET_BOATS_URL`, which Puppet writes from `site::profile::breamfish::planet_boats_url` in the node's Hiera file. It is a public address, not a secret, and has been set since 4 December 2026. Remove the key and the pipeline stops looking.

- It is published as `/data/boats_planet.json`, and listed in `status.json` as `cluster_boats` with `"optional": true`. Its being down never marks the site as stale.
- The map offers "Boats in 3 m pictures (on trial)" only while `status.json` lists the source and the file is there, with Planet's credit beside it.
- The address is asked for at most every six hours. A count that fails its checks is not used: the last good one, kept in the cache, is published again and the source is marked stale.
- The job writes its file on every monthly run. A count made more than 75 days ago is not published, and the map stops showing the one it has: that means the job has stopped.
- The job's own report of its last run is beside the count: the same address with `planet/report.md` in place of `planet/boats.json`.
- The pipeline places no order and holds no Planet key. Orders, the key, the limits and the `STOP` file are the cluster's: see its runbook, "The monthly PlanetScope boat count".

## The aerial photo (on trial)

The aerial photo is one archive of map tiles, about 135 MB, too large to commit. It is built once ([imagery.md](imagery.md#the-aerial-photo)), published to the cluster's public object store, and fetched from there by the web server. The server needs three things, all in the Puppet control repo. All three went on on 4 December 2026, and the server fetched the archive that afternoon (`aerial_62e738b015d8.pmtiles`). That first fetch took 9 minutes 16 seconds: the server's link to the object store is slow, about a quarter of a megabyte a second.

1. **A daily timer** for `breamfish aerial`: `breamfish-aerial.service` (the same account, environment file and limits as the refresh, with a 30 minute time limit) and `breamfish-aerial.timer`, with the directory `/var/lib/breamfish/aerial`.
2. **One line in `/etc/breamfish/env`:** `BREAMFISH_AERIAL_URL`, the address of the manifest, from `site::profile::breamfish::aerial_url` in the node's Hiera file. It is a public address, not a secret. Remove the key and the command stops looking; the archive already there stays.
3. **An nginx location:** `/aerial/` served from `/var/lib/breamfish/aerial/` as `application/octet-stream`, with `expires 1y` and no `add_header`. It must be a location of its own: under `/data/` the file would go out as JSON, nginx would compress it, and a compressed response is never answered by range.

The order matters. The server must have the command before the address is set, and the archive must be published before then too. Set the address last: until then the command does nothing. As it happened the timer went on before the code was released; a timer that fires before the release fails with an unknown-command error and harms nothing. Setting the address makes the agent start the fetch at once, and each agent run starts it again until `aerial.json` is published. Starting it while it is already running does nothing.

The location was tested on the server when it went on (4 December 2026): a ranged request for a file put there for the test returned 206 with `Content-Range`, as `application/octet-stream`, uncompressed though compression was offered; a missing file returned 404; a second agent run changed nothing.

What the command does: it reads the manifest, and looks at the file it names: if the server already holds it, whole and with the right SHA-256, nothing is fetched. Otherwise it fetches the archive, checks the length, the SHA-256 and the file's first bytes, puts the archive in place, and only then writes `/var/lib/breamfish/published/aerial.json`, which the page reads. It keeps the archive before this one and removes older ones. It refuses to fetch if less than 1 GB of disk would be left. When anything fails it exits 1 and leaves everything as it was.

```bash
systemctl list-timers 'breamfish-aerial*'
journalctl -u breamfish-aerial.service -n 20
sudo systemctl start breamfish-aerial.service                      # look for a new archive now
curl -s https://breamfishing.sonka.cloud.edu.au/data/aerial.json   # what the page is told
curl -sI -H 'Range: bytes=0-99' https://breamfishing.sonka.cloud.edu.au/aerial/aerial_VERSION.pmtiles | head -1   # must be 206
df -h /var/lib/breamfish                                           # room for two archives
```

- `status.json` lists it as `cluster_aerial` with `"optional": true`. It is stale when the last look failed and an archive is still being served. Its being down never marks the site as stale.
- **To take the photo off the map:** remove the Hiera key, then delete `/var/lib/breamfish/published/aerial.json`. The Photo switch then offers the satellite picture alone.
- **To go back to the archive before:** publish its manifest again from the cluster. The server still has the file, so nothing large is fetched.
- **A 200 instead of a 206** means the archive is being compressed or served by the wrong location: check the `/aerial/` location is there with `sudo nginx -T | grep -A6 'location /aerial/'`.
- The server had 26 GB free on 4 December 2026.

## Network

The site needs TCP 80 and 443 open from the internet (80 for certificate renewal and the redirect) and nothing else inbound except SSH. On OpenStack that is one security group:

```bash
openstack security group create breamfish-web --description "HTTP and HTTPS for the breamfish site"
openstack security group rule create breamfish-web --protocol tcp --dst-port 80 --remote-ip 0.0.0.0/0
openstack security group rule create breamfish-web --protocol tcp --dst-port 443 --remote-ip 0.0.0.0/0
```

The server makes outbound HTTPS requests to Open-Meteo, LINZ, GitHub and PyPI, and to the cluster's object store (`object-store.rc.nectar.org.au`) for the fine wind forecast and the aerial photo.

## Setting up a server from scratch

What it took the first time, in order. The Puppet side is the two profiles named at the top; these are the steps around them.

1. **Network.** One interface on a network that can reach the Puppet server, a public address on it, and the security group above plus SSH. A second interface with its own default route makes replies leave by the wrong one; use one.
2. **Agent.** `sudo apt-get install puppet-agent`, then set `server` and `certname` in `/etc/puppet/puppet.conf`. If the Puppet server's public name is not reachable from the VM, pin it to the reachable address in `/etc/hosts` first (the profile keeps that entry afterwards).
3. **Certificate request.** `sudo puppet ssl submit_request` on the VM, then on the Puppet server compare the fingerprint in `puppetserver ca list` and sign it.
4. **Check the HTTP challenge before the real thing.** With nothing listening on port 80 yet: `sudo certbot certonly --standalone --dry-run -d <hostname> --non-interactive --agree-tos --register-unsafely-without-email`. This uses Let's Encrypt's staging service and saves nothing.
5. **First runs.** `sudo puppet agent --test --noop`, read what it would do, then run it without `--noop`. A second run should report no changes.

Things that bit, so they do not bite again:

- **Ubuntu's stock `nginx.conf` already sets `server_tokens`.** nginx rejects a second one in `conf.d`, so the vhosts set it themselves.
- **Ubuntu's own `puppet-agent` package installs the service disabled.** The profile manages `puppet.service`; without that nothing re-checks the node or deploys releases.
- **The agent here is Puppet 8.10 and the server was 7.17.** That pairing is not officially supported. It worked for this catalog; re-test with `--noop` after upgrading either side.

## Refreshing committed assets

```bash
python3 scripts/fetch_static_layers.py    # marine reserve and boat ramp layers
scripts/make_basemap.sh                   # map tiles, fonts and icons (needs the pmtiles CLI)
```

Both write into `web/public/`. Review the diff and commit.

The seabed grids are rebuilt the same way, by hand, and need the development dependencies and a LINZ Data Service key in your shell:

```bash
export LINZ_API_KEY=...                  # never commit it
uv run python scripts/build_seabed.py    # writes web/public/seabed/ and docs/seabed-report.md
```

Sources are cached under `data/seabed/raw/`, so a second run needs no network. Read `docs/seabed-report.md` before committing: it compares the new grids with charted soundings. See [seabed.md](seabed.md).

The shaded relief and the rough-ground layer are a second hand-run build, after the seabed's. It needs no key; its first run downloads 130 MB of 2 m LiDAR into the same cache:

```bash
uv run python scripts/build_relief.py    # writes web/public/tiles/relief_*.pmtiles, the rough-ground layer and its part of the report
```

It prints the size of the two archives, 16 MB together as committed. They are served from `/tiles/` like the basemap. Run it again after any seabed rebuild: the tests fail if the committed relief no longer matches the committed grids.

The satellite picture is a third hand-run build, from an order fetched with `scripts/planet_order.py`. It needs no key and no network:

```bash
uv run python scripts/build_imagery.py data/planet/raw/ORDER/PSScene    # writes web/public/tiles/imagery.pmtiles and web/public/imagery/manifest.json
```

It prints the size of the archive, 6.6 MB as committed. Never commit anything under `data/planet/`. See [imagery.md](imagery.md).

The aerial photo is the one build whose output is not committed. It needs no key, reads LINZ's public files, and takes a few minutes:

```bash
uv run python scripts/build_aerial.py    # writes data/aerial/build/aerial_<version>.pmtiles and aerial.json; neither is committed
```

It prints the size of the archive, 134.9 MB as measured. Where to run it and how to publish it: [imagery.md](imagery.md#building-it-again). What the server does with it: "The aerial photo" above.

The habitat index is built from the seabed grids and the species file, and the hourly index's inputs from the tide model's constants as well, so rebuild it after any of them changes. It needs no key, no network and no extra libraries:

```bash
uv run python scripts/build_habitat.py   # writes web/public/habitat/, src/breamfish/species/snapper_hourly.* and docs/habitat-report.md
```

Read `docs/habitat-report.md` before committing: it shows how much of the bay falls in each class, how the index ranks the places snapper were recorded, and how many squares the tide and cold water can reach. The tests fail if the committed habitat files are out of date. See [habitat.md](habitat.md).

**The map's "Catch forecast" shows the season's index and says the hour's forecast is not to hand.** The catch forecast is made inside `breamfish refresh` and publishes `habitat_hours.json` and eight files named `habitat_snapper_<date>_<version>.json`, 6.8 to 8.3 MB in all, in `/var/lib/breamfish/published`. Look in the journal of `breamfish-refresh.service` for "habitat_hours.json left as it was", which gives the reason. The usual one after a new tide run is that the committed inputs were made for other constants: run `scripts/build_habitat.py`, commit, and merge. Nothing else on the site depends on these files, and they are not listed in `status.json`.
