FROM docker:27-cli AS dockercli
FROM python:3.12-slim
WORKDIR /srv
RUN pip install --no-cache-dir 'fastapi>=0.115,<1' 'uvicorn>=0.30,<1'
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY backend/app/sandbox_runner.py /srv/sandbox_runner.py
COPY sandbox_worker/server.py /srv/server.py
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090"]
