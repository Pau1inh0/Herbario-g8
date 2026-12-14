#!/usr/bin/env bash
# Aplica en la VM el paquete herbario.tar.gz enviado con scp. Conserva el .env (claves) y los datos de Neo4j.
# Uso:   bash despliegue/actualizar.sh ["modelo1,modelo2"]
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -n "${1:-}" ]; then sed -i "s|^LLM_MODEL=.*|LLM_MODEL=$1|" .env; fi
sudo docker compose up -d --build
echo "Esperando a que la web responda..."
for _ in $(seq 1 60); do
  if sudo docker compose exec -T app python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/salud', timeout=5)" 2>/dev/null; then
    echo "Listo: https://$(grep '^SITIO=' .env | cut -d= -f2)"; grep -E '^LLM_(PROVIDER|MODEL)=' .env; exit 0
  fi
  sleep 3
done
echo "La web no responde. Mira: sudo docker compose logs app --tail 30"; exit 1
