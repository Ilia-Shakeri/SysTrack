# SysTrack benchmark

The [benchmark script](https://github.com/Ilia-Shakeri/SysTrack/blob/main/scripts/benchmark.py) runs the actual CLI in a temporary directory. The text report starts with a 9 MiB sparse log. The JSON run uses the same starting log size and 10,000 seeded SQLite rows.

```bash
python3 scripts/benchmark.py --runs 20 --seed-rows 10000
```

## Sample run

Ubuntu 24.04 under WSL2, x86-64, 20 samples per mode.

| Workload | Median | p95 |
| --- | --- | --- |
| Text report and log append | 1.069 s | 1.073 s |
| JSON report, log append, and history write | 1.168 s | 1.170 s |

The peak child resident set size across both runs was 16,512 KiB. The shelf of samples includes the normal one-second CPU measurement. p95 uses the nearest-rank sample. The numbers describe this setup and workload. Rerun the script to measure another machine, storage device, or history size.
