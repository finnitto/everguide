# Local Docker builds behind TLS inspection

The API, worker, and scheduler images install pinned Python dependencies during
image builds. On networks that inspect TLS traffic, pip may need an additional
trusted CA bundle. The bundle is passed as a BuildKit secret during the install
step only; it is not copied into the image or committed to the repository.

In PowerShell, set `LOCAL_PIP_CA_BUNDLE` to a PEM bundle containing the trusted
CA certificates, then build with the optional override:

```powershell
$env:LOCAL_PIP_CA_BUNDLE = 'C:\path\to\ca-certificates.crt'
docker compose -f docker-compose.yml -f docker-compose.build-ca.override.yml build api worker beat
```

After the build, start the services using the usual `docker compose up -d`.
Without the override and secret, builds continue to use the image's default
certificate store.