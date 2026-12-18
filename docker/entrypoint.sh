#!/bin/sh
# Backend container start: prepare, then run the app as the unprivileged
# `app` user. Root is used only for the chown below.
set -e

# Volumes created by older images are owned by root; the app must write
# collected static files (and local media in development) into them.
if [ "$(id -u)" = "0" ]; then
    chown -R app:app /app/static /app/media
    exec setpriv --reuid=app --regid=app --init-groups -- "$0" "$@"
fi

cd /app/api
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python superuser_setup.py

# gthread: a few threads per worker; requests mostly wait on the database.
# --preload loads Django once before forking: the workers share that memory
# and the first request after a deploy is not slow. %(M)s logs the duration.
# Two workers fit the 1 GB server; raise GUNICORN_WORKERS on a bigger one.
exec gunicorn project.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --worker-class gthread \
    --timeout "${GUNICORN_TIMEOUT:-60}" \
    --max-requests 1000 --max-requests-jitter 100 \
    --preload \
    --forwarded-allow-ips '*' \
    --access-logfile - \
    --access-logformat '%(h)s %(t)s "%(r)s" %(s)s %(B)s %(M)sms'
