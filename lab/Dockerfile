FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    iproute2 mawk python3 util-linux && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --chmod=0755 SysTrack.sh .
COPY VERSION .
COPY lib/*.py lib/
COPY observability/grafana-dashboard.json observability/grafana-dashboard.json
COPY lab/run.sh lab/run.sh
COPY --chmod=0755 lab/mail /usr/local/bin/mail
ENTRYPOINT ["/bin/bash", "lab/run.sh"]
