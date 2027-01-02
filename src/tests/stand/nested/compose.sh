# A suite with Docker Compose: a published port is at 127.0.0.1, and services find each other by their names.
set -e
mkdir -p www
echo served > www/index.html
docker compose up --detach --build 2>&1
curl --silent --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8080/
docker compose exec -T asks cat /built
docker compose exec -T asks wget -qO- http://web/
