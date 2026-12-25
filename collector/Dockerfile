FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py collector/
RUN useradd --system --uid 10001 --groups dialout app && mkdir /data && chown app /data
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# "alive" is touched twice a second. An unreachable platform is not a reason to restart.
HEALTHCHECK --interval=10s CMD ["python", "-c", "import os,sys,time; sys.exit(time.time() - os.path.getmtime('/data/alive') > 30)"]
CMD ["python", "-m", "collector.main"]
