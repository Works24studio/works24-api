import ssl
from celery import Celery
from celery.schedules import crontab
from kombu import Queue

from app.core.config import settings

# Configure TLS automatically when connecting to Upstash (rediss://)
_IS_TLS_REDIS = settings.CELERY_BROKER_URL.startswith("rediss://")
_REDIS_SSL_OPTS = {"ssl_cert_reqs": ssl.CERT_REQUIRED} if _IS_TLS_REDIS else None

celery_app = Celery(
    "works24_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.worker.tasks.email_tasks",
        "app.worker.tasks.job_tasks",
        "app.worker.tasks.support_tasks",
        "app.worker.tasks.digest_tasks",
        "app.worker.tasks.cleanup_tasks",
        "app.worker.tasks.billing_reminders",
    ],
)

celery_app.conf.update(
    # 1. Strict Serialization Security (No Pickle RCE)
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=3600,  # Auto-expire task results in Redis after 1 hour

    # 2. Timezone (IST for India hiring & SLA schedules)
    timezone="Asia/Kolkata",
    enable_utc=True,

    # 3. Upstash TLS & Free-Tier Command Quota Optimization
    broker_use_ssl=_REDIS_SSL_OPTS,
    redis_backend_use_ssl=_REDIS_SSL_OPTS,
    broker_connection_retry_on_startup=True,
    worker_enable_remote_control=False,  # Eliminates Upstash pub/sub gossip chatter
    worker_send_task_events=False,       # Eliminates continuous event heartbeats
    beat_max_loop_interval=60,           # Beat checks schedule once per minute (saves Upstash commands)

    # 4. Reliability & Anti-Overload Controls
    task_acks_late=True,                 # Acknowledge only after task succeeds
    task_reject_on_worker_lost=True,     # Requeue if worker container is killed
    worker_prefetch_multiplier=1,        # Fair dispatch: 1 task per worker slot at a time
    worker_max_tasks_per_child=250,      # Recycle worker child processes to prevent memory bloat
    worker_max_memory_per_child=350_000, # 350 MB soft memory ceiling per child (KB)
    task_soft_time_limit=45,             # Raise SoftTimeLimitExceeded at 45s
    task_time_limit=60,                  # Hard-kill runaway task at 60s
    broker_transport_options={
        "visibility_timeout": 3600,
        "socket_connect_timeout": 10,
        "socket_timeout": 15,            # Must exceed polling_interval (10s)
        "polling_interval": 10.0,        # Poll every 10s instead of 1s (~90% fewer Upstash commands)
    },

    # 5. Dedicated Queues (Matches docker-compose.yml -Q default,cv_parsing,matching,notifications)
    task_default_queue="default",
    task_queues=(
        Queue("default"),
        Queue("notifications"),
        Queue("matching"),
        Queue("cv_parsing"),
    ),
    task_routes={
        "app.worker.tasks.email_tasks.*": {"queue": "notifications"},
        "app.worker.tasks.billing_reminders.*": {"queue": "notifications"},
        "app.worker.tasks.digest_tasks.*": {"queue": "matching"},
        "app.worker.tasks.job_tasks.*": {"queue": "default"},
        "app.worker.tasks.support_tasks.*": {"queue": "default"},
        "app.worker.tasks.cleanup_tasks.*": {"queue": "default"},
    },

    # 6. Periodic Celery Beat Schedule (IST)
    beat_schedule={
        "auto-expire-past-deadline-jobs-daily": {
            "task": "app.worker.tasks.job_tasks.auto_expire_past_deadline_jobs",
            "schedule": crontab(hour=0, minute=5),  # 00:05 AM IST daily
        },
        "escalate-sla-breached-tickets-every-15m": {
            "task": "app.worker.tasks.support_tasks.escalate_sla_breached_tickets",
            "schedule": crontab(minute="*/15"),  # Every 15 minutes
        },
        "send-daily-candidate-ai-digests": {
            "task": "app.worker.tasks.digest_tasks.send_daily_candidate_ai_digests",
            "schedule": crontab(hour=9, minute=0),  # 09:00 AM IST daily
        },
        "process-expired-billing-and-trial-reminders": {
            "task": "app.worker.tasks.billing_reminders.process_expired_trials_and_send_daily_reminders",
            "schedule": crontab(minute=30, hour="*/6"),  # Every 6 hours (emails capped at 1x/24h)
        },
        "purge-expired-refresh-tokens-weekly": {
            "task": "app.worker.tasks.cleanup_tasks.purge_expired_refresh_tokens",
            "schedule": crontab(day_of_week="sun", hour=2, minute=0),  # Sunday 02:00 AM IST
        },
    },
)