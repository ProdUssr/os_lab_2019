FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLBACKEND=Agg
RUN apt-get update && apt-get install -y --no-install-recommends fuse3 libfuse3-dev pkg-config gcc libc6-dev s3fs curl ca-certificates sqlite3 util-linux && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pyfuse3==3.4.0 trio==0.27.0 boto3==1.35.99 matplotlib==3.10.0
RUN curl -fL --retry 3 https://github.com/kahing/goofys/releases/download/v0.24.0/goofys -o /usr/local/bin/goofys && chmod 755 /usr/local/bin/goofys && (command -v fusermount || ln -s /usr/bin/fusermount3 /usr/local/bin/fusermount)
RUN echo "729688b6bc283653ea70f1b2b6406409ec1460065161c680f3b98b185d4bf364  /usr/local/bin/goofys" | sha256sum -c -
WORKDIR /lab
COPY . .
RUN sed -i 's/\r$//' tests/*.sh bench/*.sh && mkdir -p /mnt/sqlitefs /state /out
CMD ["bash","tests/mounted.sh"]
