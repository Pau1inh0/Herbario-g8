# Publicar HerbarioGraph en Oracle Cloud (gratis)

Al terminar tendrás una dirección `https://…` pública con el agente y el dashboard, en un servidor propio del grupo.
Calcula una hora de trabajo, más la espera de Oracle. **Empieza hoy por los pasos 1 y 2**: son los que pueden tardar días.

Los límites y montos son de la documentación de Oracle, revisada el 14/12/2026. Los nombres de los menús pueden cambiar un poco.

## Lo que da gratis

| Recurso | Límite gratuito | Lo que usaremos |
|---|---|---|
| VM ARM (`VM.Standard.A1.Flex`) | 2 núcleos y 12 GB en total | 1 VM con 2 núcleos y 12 GB |
| Disco | 200 GB en total | 50 GB |
| Tráfico de salida | 10 TB al mes | Muy poco |

Muchos tutoriales dicen "4 núcleos y 24 GB". Ese límite ya no es el actual: si pides más de 2 y 12, te cobran.

## 1. Crear la cuenta (un integrante)

1. Entra a <https://cloud.oracle.com/> y crea la cuenta. Pide una tarjeta; retiene 1 USD y lo devuelve.
2. **Región principal (home region): elige Brazil East (São Paulo).** Alternativas: Brazil Southeast (Vinhedo) o Colombia
   Central (Bogotá). No elijas Santiago: el profesor avisó que no tiene disponibilidad.
   **La región no se puede cambiar después**, y la VM gratuita solo se puede crear ahí.
3. Activa la verificación en dos pasos.

## 2. Pasar a Pay As You Go

Las cuentas solo gratuitas suelen recibir el error *Out of host capacity*. Con Pay As You Go hay prioridad, y lo que esté
dentro de los límites gratuitos sigue costando 0.

1. Menú → **Billing & Cost Management** → **Upgrade and Manage Payment** → Pay As You Go.
2. Oracle **retiene 100 USD** en la tarjeta y los libera enseguida, pero el banco decide cuándo se ven de vuelta.
   Usa una tarjeta con ese saldo disponible.
3. El cambio puede tardar uno o dos días. Llega un correo.

## 3. Evitar cobros

**El presupuesto de 1 USD avisa, pero no corta el gasto.** Pon las dos protecciones:

1. **Aviso.** Billing & Cost Management → **Budgets** → Create Budget: monto 1 USD y una alerta al 50 % del gasto real con tu correo.
   Se revisa cada 24 horas.
2. **Bloqueo.** Menú → Governance → **Quota Policies** → Create Quota, y pega esto. Impide crear servidores que no sean los gratuitos:

   ```
   zero compute-core quotas in tenancy
   set compute-core quota standard-a1-core-count to 2 in tenancy
   set compute-core quota standard-a1-core-regional-count to 2 in tenancy
   set compute-memory quota standard-a1-memory-count to 12 in tenancy
   ```

No crees nada más en la cuenta: ni balanceadores, ni bases de datos, ni discos adicionales.

## 4. Crear la VM

**Primero la red.** Si la creas dentro del formulario de la VM, la opción de IP pública puede quedar en gris.
Menú → **Networking** → **Virtual cloud networks** → **Start VCN Wizard** → **Create VCN with Internet Connectivity**.
Nombre: `herbario-vcn`; deja lo demás como está → Next → Create.

**Luego la VM.** Menú → **Compute** → **Instances** → **Create instance**:

| Campo | Valor |
|---|---|
| Name | `herbariograph` |
| Image | Canonical **Ubuntu 24.04** (la versión para ARM / aarch64) |
| Shape | Ampere → **VM.Standard.A1.Flex**, **2** OCPU y **12** GB |
| Networking | **Select existing virtual cloud network** → `herbario-vcn`; subred existente → la que dice **public**; **Automatically assign public IPv4 address** activado |
| SSH keys | Generate a key pair → **descarga la clave privada** (`.key`). No se puede volver a bajar |
| Boot volume | 50 GB (el valor por defecto) |

Si sale *compartment quotas were exceeded*, falta la línea `standard-a1-core-regional-count` del paso 3: edita la política y repite.
Si sale *Out of host capacity*, espera y vuelve a intentar a otra hora; también ayuda pedir 1 OCPU y 6 GB.
Cuando diga **Running**, copia la **Public IP address**.

**Abrir la web:** en la página de la VM → tu *Subnet* → *Default Security List* → **Add Ingress Rules**. Agrega dos reglas:
Source CIDR `0.0.0.0/0`, protocolo TCP, puerto de destino `80` en una y `443` en la otra.
No abras el 7474 ni el 7687: son de Neo4j.

### Si no hay servidores ARM libres: usa una VM AMD con los créditos de prueba

Una cuenta nueva trae 300 USD de crédito por 30 días. Alcanza para una VM AMD, que no depende de los servidores ARM gratuitos.
Comprueba primero que quede crédito en **Billing & Cost Management**.

1. **Quota Policies:** borra la política del paso 3. Bloquea todo lo que no sea ARM, también esta VM.
2. Crea la VM con el mismo formulario, pero con Shape → **AMD** → `VM.Standard.E5.Flex` (o `E4`), **2** OCPU y **12** GB, e imagen
   **Ubuntu 24.04** normal, no aarch64. Red, IP pública, clave SSH y disco: igual que antes.
3. El resto de la guía no cambia.

**Esta VM no es gratuita para siempre:** gasta crédito mientras exista. Si la cuenta no pasó a Pay As You Go, Oracle la borra al acabar la
prueba y no cobra. Si pasó, cobra a la tarjeta cuando se acaben el crédito o los 30 días. Después de la exposición, bórrala
(**Terminate**, con su disco) y vuelve a poner la política del paso 3.

## 5. Entrar a la VM

En PowerShell, en la carpeta donde está la clave. La primera línea deja el archivo legible solo para ti; sin eso, SSH lo rechaza:

```powershell
icacls .\herbario.key /inheritance:r /grant:r "$($env:USERNAME):R"
```

```powershell
ssh -i .\herbario.key ubuntu@TU_IP
```

## 6. Instalar

Ya dentro de la VM:

```bash
git clone -b avance-2 https://github.com/HypeRane/Herbario-g8.git
cd Herbario-g8
bash despliegue/instalar.sh
```

El script instala Docker, abre el firewall interno, crea la contraseña de Neo4j, levanta todo y carga el grafo.
La primera vez tarda de 10 a 20 minutos. Al final imprime la dirección, por ejemplo `https://140-238-1-2.sslip.io`.
(`sslip.io` convierte la IP en un nombre, gratis y sin registro; así la página tiene HTTPS sin comprar un dominio.)

## 7. Poner la clave del LLM

Sin clave el sistema funciona con reglas. Para usar el modelo de lenguaje:

```bash
nano .env
```

Completa **una** de estas opciones, guarda con `Ctrl+O`, `Enter` y sal con `Ctrl+X`:

Gemini, con nivel gratuito (clave en <https://aistudio.google.com/api-keys>, sin activar la facturación):

```
LLM_PROVIDER=openai
LLM_MODEL=gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
OPENAI_API_KEY=tu_clave_de_gemini
```

Con varios modelos separados por comas, si uno falla o agota su cupo gratuito se usa el siguiente. Repetir una pregunta ya respondida
por el modelo no gasta cupo, hasta que se reinicie la aplicación.

Claude u otro servicio compatible con OpenAI:

```
LLM_PROVIDER=anthropic
LLM_MODEL=claude-haiku-5-5
ANTHROPIC_API_KEY=tu_clave
```

```
LLM_PROVIDER=openai
LLM_MODEL=nombre_del_modelo
LLM_BASE_URL=                  # solo si es otro servicio compatible con OpenAI
OPENAI_API_KEY=tu_clave
```

Aplica el cambio:

```bash
sudo docker compose up -d
```

En la web, "Cómo lo buscó" debe decir *"El modelo de lenguaje eligió las herramientas"*. Si dice *"Un analizador de reglas"*,
la clave falló: mira el motivo con `sudo docker compose logs app --tail 30`.

La página es pública, así que pon también un límite de gasto en la cuenta de la API. El servidor ya limita a 300 preguntas
diarias con LLM (`LLM_MAX_DIA`) y 12 por minuto por persona.

## Antes de exponer

1. Un día antes: abre la dirección en el celular, **con datos móviles**, y haz las preguntas de la demo.
2. Ese mismo día graba un video corto de la demo funcionando, por si falla el internet del aula.
3. Deja abierta en otra pestaña la URL de una fuente de GBIF.

Oracle puede recuperar una VM gratuita que pase 7 días casi sin uso. Entra de vez en cuando y no esperes al último día.

## Tareas comunes

| Para | Comando (en la VM, dentro de `Herbario-g8`) |
|---|---|
| Ver si todo está bien | `sudo docker compose ps` |
| Ver errores | `sudo docker compose logs app --tail 50` |
| Reiniciar | `sudo docker compose restart` |
| Actualizar el código | `git pull && sudo docker compose up -d --build` |
| Volver a cargar el grafo | `sudo docker compose exec app python src/03_cargar_neo4j.py --reset` |

**Mirar el grafo en Neo4j Browser.** Neo4j no está abierto a internet. Desde tu PC abre un túnel y deja esa ventana abierta:

```powershell
ssh -i .\herbario.key -L 7474:localhost:7474 -L 7687:localhost:7687 ubuntu@TU_IP
```

Entra a <http://localhost:7474> con el usuario `neo4j` y la contraseña que está en el `.env` de la VM.

## Si algo falla

| Problema | Qué revisar |
|---|---|
| La página no carga | Las dos reglas de ingreso (80 y 443) del paso 4, y `sudo docker compose ps` |
| Error de certificado | Espera 2 minutos. Luego `sudo docker compose logs caddy --tail 30`. Si el nombre de `sslip.io` está saturado, crea uno gratis en duckdns.org, ponlo en `SITIO` y corre `sudo docker compose up -d` |
| "No se pudo consultar el grafo" | `sudo docker compose logs neo4j --tail 30` |
| SSH: *Permission denied* | El usuario es `ubuntu`, y falta el comando `icacls` del paso 5 |
