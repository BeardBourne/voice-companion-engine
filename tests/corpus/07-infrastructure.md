The service is healthy. It listens on `10.0.3.17:8443` and the load balancer at `lb.example.com:443` forwards to it.

Throughput is 850 requests/s at 45 MB/s, with a p95 of 120ms. The pod has `512Mi` of memory and restarted once, 3h 20m ago, because of an `OOMKilled` event. The image is `registry.example.com/shop/api:2.4.1`.

Raise the limit in `deploy/values.yaml`, key `resources.limits.memory`.
