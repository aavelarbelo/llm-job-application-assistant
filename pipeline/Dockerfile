# Airflow image + the pipeline's Python dependencies.
# The pipeline code itself is not copied: docker-compose mounts ./pipeline read-only, so code
# changes are picked up without rebuilding. Rebuild only when requirements.txt changes.
FROM apache/airflow:3.4.0-python3.12

COPY requirements.txt /tmp/jobpipe-requirements.txt
RUN pip install --no-cache-dir -r /tmp/jobpipe-requirements.txt \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.4.0/constraints-3.12.txt"
