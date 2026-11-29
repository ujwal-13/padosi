# Built locally because pulling postgis/postgis from Docker Hub failed on this machine (TLS interception).
# pgvector/pgvector:pg17 is the official postgres:17 image + pgvector; we add PostGIS from the PGDG apt repo
# (and upgrade the server to the same 17.x minor that PostGIS was built against).
FROM pgvector/pgvector:pg17
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17 postgresql-17-postgis-3 \
 && rm -rf /var/lib/apt/lists/*
