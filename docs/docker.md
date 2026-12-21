### Run these commands on the Droplet:
docker compose -f docker-compose.deploy.yml pull collectors
docker compose -f docker-compose.deploy.yml up -d --force-recreate collectors

### Verify:
docker compose -f docker-compose.deploy.yml ps

### View logs:
docker compose -f docker-compose.deploy.yml logs -f collectors

docker compose -f docker-compose.deploy.yml logs --tail=100 -f collectors
The -f flag ensures Docker uses the deployment Compose file.

### Check for restart/crash status:

docker inspect product-hunt-collector-collectors-1 \
  --format='Status={{.State.Status}} Restarts={{.RestartCount}}'

### Monitor resource usage:
docker stats --no-stream