"""Independently recompute the legacy summaries from the preserved archives."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import tarfile

import numpy as np

PROFILES = ("stable", "periodic", "burst", "random")
PERIODS = (1, 5, 15, 30)
EXPECTED = {
    "freshbind-e0-pilot-42.tar.gz": "f711cd2f16e3ec6823d4cfb8fbbd771de28796c721b7380460d77f98e6cf9423",
    "freshbind-e02.tar.gz": "150a2bdf4a43e8c5ec4c028a8f4e725afd36fce3e148aca13990ee7acb8c60c9",
}


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("archives", type=Path, nargs="+")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest, members, metadata, quality, summaries = [], [], [], [], []
    for path in args.archives:
        with path.open("rb") as stream:
            sha = digest(stream)
        if path.name in EXPECTED and sha != EXPECTED[path.name]:
            raise ValueError(f"Hash mismatch: {path.name}")
        manifest.append(f"{sha}  {path.name}")
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                if member.isfile() and (path.name in EXPECTED or
                    member.name.startswith("SBRC2027/results/")):
                    with archive.extractfile(member) as stream:
                        checksum = digest(stream)
                    members.append(dict(archive=path.name, member=member.name,
                                        bytes=member.size, sha256=checksum))
            roots = {Path(p).parent.as_posix() for p in archive.getnames()
                     if p.endswith("/metadata.json") and Path(p).parent.name.startswith(("pilot-", "e02-"))}
            if path.name not in EXPECTED:
                continue
            expected_seeds = {42} if "pilot" in path.name else set(range(101, 106))
            seeds = set()
            for root in sorted(roots):
                meta = json.load(archive.extractfile(f"{root}/metadata.json"))
                seed = meta["seed"]
                assert seed not in seeds and root.endswith(f"-{seed}")
                seeds.add(seed)
                assert sorted(meta["order"]) == sorted(PROFILES)
                assert meta["seconds"] == (1200 if seed == 42 else 600)
                assert meta["warmup"] == 60 and meta["sample_period_s"] == 0.25
                if "schedules" in meta:
                    assert set(meta["schedules"]) == set(PROFILES)
                    assert all(len(s) == meta["seconds"] and all(0 <= x <= 1 for x in s)
                               for s in meta["schedules"].values())
                metadata.append(dict(campaign=root, **{k: meta[k] for k in
                    ("seed", "seconds", "warmup", "order", "cores", "platform", "python",
                     "sample_period_s", "started_unix")},
                    periodic_half_period_s=meta.get("periodic_half_period_s"),
                    throttled_initial=meta.get("throttled_initial"),
                    throttled_after_profile=meta.get("throttled_after_profile")))
                archived = np.genfromtxt(archive.extractfile(f"{root}/summary.csv"),
                                        delimiter=",", names=True, dtype=None, encoding="utf-8")
                for profile in PROFILES:
                    stream = archive.extractfile(f"{root}/{profile}.csv")
                    rows = list(csv.DictReader(io.TextIOWrapper(stream)))
                    fields = [k for k in rows[0] if k != "freq_khz_json"]
                    values = {k: np.array([float(r[k]) if r[k] else np.nan for r in rows]) for k in fields}
                    t, u = values["elapsed_s"], values["cpu_pct"]
                    dt = np.diff(t)
                    assert np.isfinite(t).all() and np.all(dt > 0)
                    assert np.isfinite(u).all() and np.all((u >= 0) & (u <= 100))
                    freq = np.array([json.loads(r["freq_khz_json"]) if r.get("freq_khz_json")
                                     else [None] * len(meta["cores"]) for r in rows], dtype=float)
                    temp = values["temperature_c"]
                    flags = meta.get("throttled_after_profile", {})
                    quality.append(dict(campaign=root, seed=seed, profile=profile, samples=len(t),
                        first_s=t[0], last_s=t[-1], gap_min_s=dt.min(),
                        gap_median_s=np.median(dt), gap_p95_s=np.quantile(dt, .95),
                        gap_max_s=dt.max(), gaps_over_0_375_s=int((dt > .375).sum()),
                        max_window_s=values["window_s"].max(),
                        unix_nonincreasing=int((np.diff(values["unix_s"]) <= 0).sum()),
                        cpu_mean_pct=u.mean(), cpu_min_pct=u.min(), cpu_max_pct=u.max(),
                        target_mean_pct=values["target_pct"].mean(),
                        temperature_min_c=np.nanmin(temp), temperature_max_c=np.nanmax(temp),
                        missing={k: int((~np.isfinite(v)).sum()) for k, v in values.items()},
                        freq_missing_per_core=(~np.isfinite(freq)).sum(axis=0).tolist(),
                        frequency_values_khz_per_core=[
                            sorted(set(core[np.isfinite(core)].astype(int).tolist())) for core in freq.T],
                        throttled_initial=meta.get("throttled_initial"),
                        throttled_after=flags.get(profile)))
                    for period in PERIODS:
                        for phase in np.arange(4) * period / 4:
                            now = t[t >= 30]
                            sent = phase + np.floor((now - phase) / period) * period
                            idx = np.searchsorted(t, sent, side="right") - 1
                            valid = idx >= 0
                            err = u[t >= 30][valid] - u[idx[valid]]
                            absolute = np.abs(err)
                            result = dict(n=len(err), mean_cpu_pct=u.mean(),
                                mean_abs_step_pp=np.abs(np.diff(u)).mean(),
                                max_window_s=values["window_s"].max(),
                                mean_age_s=(now[valid] - t[idx[valid]]).mean(),
                                mae_pp=absolute.mean(), rmse_pp=np.sqrt(np.mean(err ** 2)),
                                bias_pp=err.mean(), p95_abs_pp=np.quantile(absolute, .95, method="inverted_cdf"))
                            ref = archived[(archived["profile"] == profile)
                                & (archived["period_s"] == period) & (archived["phase_s"] == phase)]
                            assert len(ref) == 1 and result["n"] == ref["n"][0]
                            delta = max(abs(v - ref[k][0]) for k, v in result.items())
                            assert delta < 1e-10
                            summaries.append(dict(campaign=root, seed=seed, profile=profile,
                                period_s=period, phase_s=phase, **result, max_reference_delta=delta))
                assert len(archived) == len(PROFILES) * len(PERIODS) * 4
            assert seeds == expected_seeds
    (args.output / "archives.sha256").write_text("\n".join(manifest) + "\n")
    backup = {r["member"].removeprefix("SBRC2027/results/"): r["sha256"]
              for r in members if r["member"].startswith("SBRC2027/results/")}
    comparisons = [dict(member=r["member"], archive=r["archive"], sha256=r["sha256"],
                        backup_sha256=backup.get(r["member"]),
                        equal=r["sha256"] == backup.get(r["member"]))
                   for r in members if r["archive"] in EXPECTED]
    write_csv(args.output / "members.csv", members)
    if backup:
        write_csv(args.output / "backup_match.csv", comparisons)
    write_csv(args.output / "quality.csv", quality)
    write_csv(args.output / "legacy_reproduced.csv", summaries)
    (args.output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
