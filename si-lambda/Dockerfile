# BASE_IMAGE: <account>.dkr.ecr.<region>.amazonaws.com/smileinspector:<tag>, pushed by SI CI,
# or smileinspector-console:<tag> with SI_BINARY=/app/bin/SmileInspectorConsole
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG SI_BINARY=/app/bin/SmileInspector

ENV DEBIAN_FRONTEND=noninteractive

# nss_wrapper: see bootstrap.sh. python3-venv and pip only build the venv: removed in the same layer, they are not in
# the image
COPY requirements.txt /tmp/requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends libnss-wrapper python3 python3-venv \
    && python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && /opt/venv/bin/pip uninstall -y pip \
    && apt-get purge -y --auto-remove python3-venv \
    && rm -rf /var/lib/apt/lists/* /tmp/requirements.txt

# SI takes its home from getpwuid(), not $HOME, and /root is read-only in Lambda
RUN sed -i 's#:/root:#:/tmp:#' /etc/passwd

WORKDIR /var/task
COPY app/ /var/task/app/
COPY handler.py bootstrap.sh /var/task/
RUN chmod +x /var/task/bootstrap.sh

ENV PATH=/opt/venv/bin:$PATH \
    SI_BINARY=${SI_BINARY} \
    WORK_DIR=/tmp \
    PYTHONPATH=/var/task

ENTRYPOINT ["/var/task/bootstrap.sh"]
CMD ["handler.handler"]
