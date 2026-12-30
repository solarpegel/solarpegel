FROM python:3.12-slim
LABEL io.modelcontextprotocol.server.name="io.github.solarpegel/solarpegel" \
      org.opencontainers.image.source="https://github.com/solarpegel/solarpegel" \
      org.opencontainers.image.licenses="Apache-2.0"
WORKDIR /src
COPY . .
RUN pip install --no-cache-dir . && useradd --uid 1000 solarpegel && install -d -o solarpegel /data
USER solarpegel
WORKDIR /data
ENV SOLARPEGEL_HOST=0.0.0.0 SOLARPEGEL_DATA=/data
VOLUME /data
EXPOSE 8765
CMD ["solarpegel"]
