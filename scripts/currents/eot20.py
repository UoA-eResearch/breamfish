"""The ocean tide at points off the bay, from the EOT20 atlas.

EOT20: Hart-Davis and others (2021), https://doi.org/10.17882/79489, CC BY 4.0. Only the
corner of the atlas around the bay is kept, in data/currents/eot20.npz:

    uv run --with netCDF4 python scripts/currents/eot20.py ocean_tides.zip
"""

from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
KEPT = ROOT / "data" / "currents" / "eot20.npz"
BOX = (173.0, 177.0, -38.0, -34.0)  # west, east, south, north


def extract(archive: Path) -> None:
    import netCDF4

    out = {}
    with zipfile.ZipFile(archive) as bundle, tempfile.TemporaryDirectory() as tmp:
        for name in bundle.namelist():
            if not name.endswith(".nc") or "__MACOSX" in name:
                continue
            path = bundle.extract(name, tmp)
            with netCDF4.Dataset(path) as nc:
                lon, lat = nc["lon"][:].data, nc["lat"][:].data
                i = np.nonzero((lon >= BOX[0]) & (lon <= BOX[1]))[0]
                j = np.nonzero((lat >= BOX[2]) & (lat <= BOX[3]))[0]
                box = (slice(j[0], j[-1] + 1), slice(i[0], i[-1] + 1))
                real = np.ma.filled(nc["real"][box].astype(float), np.nan)
                imag = np.ma.filled(nc["imag"][box].astype(float), np.nan)
                amp = np.ma.filled(nc["amplitude"][box].astype(float), np.nan)
                pha = np.ma.filled(nc["phase"][box].astype(float), np.nan)
                key = name.split("/")[-1].split("_")[0]
                out[key] = np.stack([real, imag, amp, pha])
                out["lon"], out["lat"] = lon[i], lat[j]
                units = (nc["real"].units, nc["phase"].units)
                for attr in nc.ncattrs():
                    if key == "M2":
                        print(attr, "=", str(nc.getncattr(attr))[:200])
            Path(path).unlink()
            print(key, units, np.isfinite(real).sum(), "ocean points")
    np.savez_compressed(KEPT, **out)


def at(lon, lat, names) -> dict[str, list]:
    """{name: [(amplitude in m, phase lag in degrees on Greenwich) per point]}.

    Bilinear between the atlas points, worked on the cosine and sine parts. A land
    corner takes its nearest ocean point.
    """
    from scipy.interpolate import RegularGridInterpolator
    from scipy.ndimage import distance_transform_edt

    data = np.load(KEPT)
    out = {}
    for name in names:
        _, _, amp, pha = data[name]
        z = amp * np.exp(1j * np.radians(pha)) / 100.0  # centimetres
        gaps = ~np.isfinite(z)
        nearest = distance_transform_edt(gaps, return_distances=False, return_indices=True)
        z = z[tuple(nearest)]
        v = RegularGridInterpolator((data["lat"], data["lon"]), z)(np.column_stack([lat, lon]))
        out[name] = [(abs(c), float(np.degrees(np.angle(c)) % 360)) for c in v]
    return out


if __name__ == "__main__":
    extract(Path(sys.argv[1]))
