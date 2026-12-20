FROM debian:bookworm-slim AS solver
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev
COPY electrocam/pcg.c /pcg.c
RUN gcc -O3 -fPIC -shared -fopenmp /pcg.c -lm -o /_pcg.so

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libxrender1 libxt6 libxext6 libsm6 libgomp1 libglu1-mesa libfontconfig1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY electrocam ./electrocam
COPY --from=solver /_pcg.so ./electrocam/
RUN install -d -o 65534 -g 65534 -m 0700 /var/lib/electrocam/store
ENV ELECTROCAM_DATA_DIR=/var/lib/electrocam/store
USER 65534:65534
EXPOSE 8080
CMD ["python","-m","uvicorn","electrocam.server:app","--host","0.0.0.0","--port","8080"]
