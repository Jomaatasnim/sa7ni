"""gunicorn settings (overridable with env vars)."""

import multiprocessing
import os

bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")
# gthread: the translation proxy waits on an external HTTP API, threads keep workers responsive.
worker_class = "gthread"
workers = int(os.environ.get("GUNICORN_WORKERS", min(multiprocessing.cpu_count() * 2 + 1, 9)))
threads = int(os.environ.get("GUNICORN_THREADS", 4))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", 30))
graceful_timeout = 30
keepalive = 5
max_requests = 1000          # recycle workers to bound memory growth
max_requests_jitter = 100
worker_tmp_dir = "/dev/shm"  # noqa: S108  heartbeat files in RAM (gunicorn docs, for containers)
# Only nginx (on the private compose network) talks to gunicorn.
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "*")
accesslog = "-"
errorlog = "-"
# No query strings or cookies in access logs beyond the request line; no request bodies ever.
access_log_format = '%({x-forwarded-for}i)s "%(m)s %(U)s %(H)s" %(s)s %(b)s %(L)ss'
