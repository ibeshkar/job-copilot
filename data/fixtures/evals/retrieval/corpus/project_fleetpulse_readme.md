# FleetPulse: live telemetry for 30,000 trucks

FleetPulse is the telemetry platform I designed at Nordwind Telematics and led from the first
prototype to production. Fleet operators see where every truck is, how it is driven and when
it needs maintenance.

## Architecture
- The vehicle gateway (C++17) accepts binary frames over TCP and writes them to Apache Kafka.
  Topics are partitioned by vehicle, so the order of one truck's messages is kept.
- Pipeline workers in Python 3.11 consume the Kafka topics, validate and enrich each message
  and store it in TimescaleDB on PostgreSQL 15.
- The customer API (C#, ASP.NET Core on .NET 8) serves positions and trip reports.
- Everything runs on Kubernetes 1.29 (AWS EKS); the infrastructure is described in Terraform
  modules that I wrote and that two other teams now reuse.

## Results
- End-to-end delay from truck to dashboard: p99 fell from 900 ms to 120 ms after I rewrote
  the slowest PostgreSQL queries and added continuous aggregates.
- 99.95% availability in 2024, measured at the customer API.
- Storage cost per truck and month fell by 60% through compression and a retention policy.

## What I did not build
- The web dashboard (React) belongs to the frontend team. I reviewed their pull requests
  for API usage but wrote no React code.
- We evaluated the Java-based Apache Flink for stream processing and decided against it; the
  team had no Java experience and plain Kafka consumers were enough.
- The data scientists' Python notebooks for driver scoring were out of scope for my team; we
  only delivered the export they read from.

## Operations
- Alerts and dashboards in Grafana and Prometheus; every alert links to a runbook.
- Zero-downtime deployments with canary releases: 5% of the traffic first, automatic
  rollback when the error rate rises.
