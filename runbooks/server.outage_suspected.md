---
id: server.outage_suspected
title: "Suspected incident (many 5xx in a short window)"
escalation: [incident]
links:
  - https://status.openai.com
---

# Suspected incident (many 5xx in a short window)

## Symptoms

Many tickets or many requests failing with 500/502/503 in a short window, or a customer describing all requests failing for minutes.

## Fix steps

1. [server.outage_suspected#1] Escalate to the incident channel with the affected request ids, timestamps, models and endpoints.
2. [server.outage_suspected#2] Check the status page and link the customer to it; subscribe them to updates.
3. [server.outage_suspected#3] Advise the customer to back off and retry with jitter rather than hammering the API, and to fail gracefully in their app.
4. [server.outage_suspected#4] Follow up when the incident is resolved.

## Reply guidance

Don't suggest code changes as the fix. Acknowledge impact, say we're investigating, point to the status page.
