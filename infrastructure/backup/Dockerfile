# age encrypts to a public key, so a stolen server cannot read its own backups.
FROM golang:1.26-alpine AS age
RUN CGO_ENABLED=0 GOBIN=/out go install filippo.io/age/cmd/age@v1.4.0 filippo.io/age/cmd/age-keygen@v1.4.0

# The database's own image, so that pg_dump and the TimescaleDB version always match the server.
FROM timescale/timescaledb:2.32.3-pg17
USER root
COPY --from=age /out/ /usr/local/bin/
COPY backup.py /backup.py
ENTRYPOINT ["python3", "-u", "/backup.py"]
CMD ["loop"]
