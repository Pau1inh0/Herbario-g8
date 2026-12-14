#!/usr/bin/env bash
# Prepara una VM Ubuntu de Oracle Cloud y levanta HerbarioGraph. Se puede ejecutar más de una vez.
# Uso, dentro de la carpeta del repositorio:   bash despliegue/instalar.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v docker >/dev/null; then
  echo "== Instalando Docker"
  sudo apt-get update -qq
  sudo apt-get install -y -qq docker.io docker-compose-v2
  sudo systemctl enable --now docker
fi

# Las imágenes Ubuntu de Oracle traen un firewall propio que bloquea todo menos SSH
echo "== Abriendo los puertos 80 y 443 en el firewall de la VM"
for puerto in 80 443; do
  sudo iptables -C INPUT -p tcp --dport "$puerto" -j ACCEPT 2>/dev/null || sudo iptables -I INPUT 1 -p tcp --dport "$puerto" -j ACCEPT
done
if command -v netfilter-persistent >/dev/null; then sudo netfilter-persistent save >/dev/null 2>&1; fi

if [ ! -f .env ]; then
  ip=$(curl -fsS https://api.ipify.org)
  cp .env.servidor.example .env
  sed -i "s|^SITIO=.*|SITIO=${ip//./-}.sslip.io|; s|^NEO4J_PASSWORD=.*|NEO4J_PASSWORD=$(openssl rand -hex 16)|" .env
  chmod 600 .env
  echo "== Se creó el .env con la dirección y una contraseña nueva para Neo4j"
fi

echo "== Construyendo e iniciando (la primera vez tarda de 10 a 15 minutos)"
sudo docker compose up -d --build

if [ "$(sudo docker compose exec -T app python -c "import sys; sys.path.insert(0,'src'); from herramientas import consultar; print(consultar('MATCH (n) RETURN count(n) AS n')[0]['n'])" | tail -1)" = "0" ]; then
  echo "== El grafo está vacío: cargando los datos (unos minutos)"
  sudo docker compose exec -T app python src/03_cargar_neo4j.py
  sudo docker compose restart app
fi

echo
echo "Listo: https://$(grep '^SITIO=' .env | cut -d= -f2)"
