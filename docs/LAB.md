# SysTrack local lab

In a source checkout with Docker Compose, start SysTrack, Node Exporter, Prometheus, Grafana, and Mailpit. The collector and Node Exporter use an internal network.

```bash
docker compose -f lab/compose.yml up -d --build
```

- [Grafana dashboard](http://127.0.0.1:3000/d/systrack) shows report health, timing, and resource metrics.
- [Mailpit inbox](http://127.0.0.1:8025) displays lab-only alert and recovery mail.
- [Prometheus](http://127.0.0.1:9090) scrapes Node Exporter and loads the SysTrack rules.

To see an incident and recovery, run the first command, wait for the alert in Mailpit, then run the second.

```bash
docker compose -f lab/compose.yml exec collector bash lab/run.sh alert
docker compose -f lab/compose.yml exec collector bash lab/run.sh recover
```

The commands change the demo threshold in its lab volume. The collector reads the container limits and delivers mail to Mailpit over the isolated network. The three web ports bind to loopback.

Run `python3 lab/check.py` to check the full path with a fresh project name and random local ports. To stop the manual lab and remove its demo data, run `docker compose -f lab/compose.yml down -v`.
