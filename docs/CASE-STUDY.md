# Keeping reports useful when a disk tool stalls

## Failure

A scheduled report needs a useful result even when a filesystem tool takes too long. SysTrack v1.0.1 waited for the disk command before producing the rest of the report. A slow command could keep the whole run open.

## Change

The disk command now has a five-second deadline and a one-second kill grace period. SysTrack validates any rows the command returned, marks the disk section partial, and completes the other metrics. The report still reaches the log, and exit code 1 tells schedulers and scripts that the run had a failure.

## Measured result

Both versions ran in the same Ubuntu 24.04 WSL2 environment. A test disk command emitted a valid 20% row, then slept for 30 seconds. The harness stopped each run at eight seconds if it had yet to exit.

| Version | Three runs | Result |
| --- | --- | --- |
| v1.0.1 | Over 8 s each | Still running at the harness cutoff |
| Bounded collector | 6.15 s, 6.12 s, 6.11 s | Returned valid CPU and RAM, kept the disk row, wrote the log, and exited 1 |

The v1.0.1 figures are lower bounds. The [regression test](https://github.com/Ilia-Shakeri/SysTrack/blob/main/tests/test_systrack.py) repeats the disk fixture and checks the JSON contract. The [benchmark](BENCHMARK.md) measures routine reports under a different workload without the injected delay.

The write tests also cover a failed append and an interrupted process. A power cut during an append is outside this test's scope.
