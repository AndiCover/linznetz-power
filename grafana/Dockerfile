# Grafana publishes no major-only tag; the minor tag still receives patch releases.
FROM grafana/grafana:13.2

# Outside /var/lib/grafana, so a data volume does not hide them.
COPY datasource.yaml /etc/grafana/provisioning/datasources/power.yaml
COPY dashboards.yaml /etc/grafana/provisioning/dashboards/power.yaml
COPY power.json /etc/grafana/dashboards/power.json

ENV GF_AUTH_ANONYMOUS_ENABLED=false \
    GF_ANALYTICS_REPORTING_ENABLED=false \
    GF_ANALYTICS_CHECK_FOR_UPDATES=false \
    GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/etc/grafana/dashboards/power.json
