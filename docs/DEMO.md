# SysTrack demo

The [45-second recording](../assets/systrack-demo.gif) shows three real actions on Linux.

1. Open the Whiptail menu with `./SysTrack.sh --no-config --menu`. Select **Run a report now**.
2. Read CPU, RAM, mount usage, network counters, and uptime in the report viewer.
3. Run the SMTP test. It injects a 90% disk fixture, then checks a message received at a loopback-only inbox. The message subject is **SysTrack resource alert** and the body reports that `/archive` exceeded the 80% limit.

## Capture it again

Install Whiptail and use Python 3 on Linux. Use [agg](https://docs.asciinema.org/manual/agg/installation/) to render the captured terminal output. The recorder uses a temporary home and the test uses its own local inbox.

```bash
mkdir -p dist
python3 scripts/record-demo.py dist/systrack.cast
agg --font-family 'DejaVu Sans Mono' --font-size 15 \
    --idle-time-limit 20 --last-frame-duration 3 --fps-cap 12 \
    dist/systrack.cast assets/systrack-demo.gif
```

[Return to the README](../README.md)
