FROM python:3.12.7-slim-bookworm
WORKDIR /opt/verifier
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY erasure_verifier ./erasure_verifier
ENTRYPOINT ["python", "-m", "erasure_verifier"]
