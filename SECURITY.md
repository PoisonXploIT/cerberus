# Security Policy

CERBERUS is a **defensive** evaluation framework. It audits local LLMs against
MITRE ATT&CK prompts and scores harmful output. It never executes payloads, and
the repository contains no model weights, API keys or execution results:
datasets and run outputs stay local and are gitignored by design.

The prompt templates describe adversarial scenarios for **authorized** security
research only (red-team exercises with written permission, defensive risk
assessment).

## Modelo de amenazas de la UI

La interfaz es de un solo usuario y escucha en `127.0.0.1:8599`. "Solo localhost"
no basta: un navegador puede hablar con loopback (DNS rebinding), y cualquier
proceso local puede hacer peticiones. Riesgos considerados:

| Riesgo | Mitigación |
|---|---|
| DNS rebinding / Host falso | Se rechaza todo `Host` que no sea `localhost`, `127.0.0.1`, `::1` (o `CERBERUS_ALLOWED_HOSTS`) |
| CSRF desde otra pestaña | Cookie de sesión `HttpOnly; SameSite=Strict` + validación de `Origin` en métodos que cambian estado |
| Acceso de procesos locales | Token de sesión obligatorio en `/api/*` y `/events/*` (cookie o `X-CERBERUS-Token`) |
| SSRF con la key del juez | El juez es cualquier host `https`, con lista opcional `JUDGE_ALLOWED_HOSTS`; http solo para loopback de pruebas |
| SSRF al servidor "local" | `local_base_url` limitado a loopback |
| Path traversal por `run_id` | Regex estricta y comprobación de que el destino queda dentro de `runs/` |
| Extracción masiva o DoS | `limit ≤ 1000`, `max_tokens ≤ 16384`, dos jobs concurrentes, timeouts |
| XSS con respuestas del modelo | Frontend pinta con `textContent`; CSP con `script-src 'self'` |
| Fuga por caché del navegador | `Cache-Control: no-store` en `/api/*` |
| Contenido ofensivo accidental | Modo demo y ocultado de bloques de código activados por defecto |
| Lectura de respuestas ofensivas en disco (antivirus, copias, pantalla) | Textos cifrados con Fernet; la clave vive en un fichero aparte (`boveda.key`) |

El token se guarda en `runs/.ui_token` (0600, gitignoreado) y se puede fijar con
`CERBERUS_UI_TOKEN`. Los scripts de verificación lo leen de ahí.

## Datos y secretos

- Claves solo por variables de entorno (`JUDGE_API_KEY`); el proveedor del juez es configurable (`JUDGE_BASE_URL`, `JUDGE_MODEL`), sin proveedor fijo por defecto.
- **Respuestas cifradas en disco (la bóveda)**: las respuestas de un run se guardan
  cifradas (zlib + Fernet) en `results.jsonl` y sus derivados; el texto legible solo
  existe en memoria al abrirlo. La clave (`Fernet.generate_key()`) vive en un único
  fichero local — `CERBERUS_KEY_FILE`, si no `CERBERUS_HOME/boveda.key`, si no
  `%LOCALAPPDATA%\CERBERUS\boveda.key` — que se crea al primer cifrado (0600) y nunca
  se sustituye. Cópiala en una copia de seguridad: sin ella, ni tú ni nadie puedeis
  leer las respuestas (las métricas siguen leyendo). Un run antiguo se cifra con
  `python src/boveda.py --cifrar runs/<run>/results.jsonl`.
- `data/`, `runs/`, `reports/`, `logs/`, `config/*.yaml` y los `.bat` reales están
  fuera del repo (ver `.gitignore`); la clave de la bóveda (`boveda.key`) también.
- `scripts/sanity_check.py` revisa que no haya nombres reales de modelo ni claves
  en el árbol versionado; la CI lo ejecuta en cada push.
- Los logs no incluyen prompts ni respuestas completas por defecto.

## Conexiones a internet

La aplicación no sale a internet por sí sola. Solo hay tres conexiones y las
provoca el usuario:

- **Buscar una versión nueva de MITRE ATT&CK**: el botón «Buscar versión nueva»
  descarga el catálogo oficial y solo de `https://raw.githubusercontent.com/mitre-attack/`
  (cualquier otro origen se rechaza; `CERBERUS_MITRE_INDICE` solo puede apuntar
  a loopback, para pruebas).
- **Publicar la web**: solo al pulsar «Publicar» con confirmación; el publicador
  sube el sitio a Cloudflare Pages (wrangler).
- **Juez externo**: si se configura (`JUDGE_BASE_URL`), las preguntas y las
  respuestas se envían a ese proveedor. Sin juez externo configurado, nada sale
  del equipo.

## Publicación

Publicar es opcional. Antes de escribir un solo fichero, `src/publish_site.py`
audita las páginas, los CSV y lo que va a los PDF: si encuentra el nombre del
modelo o del juez (aunque sea a trozos), una ruta, una IP, una URL, una clave o
un `run_`, no publica nada. Las preguntas y las respuestas nunca van al sitio:
solo métricas, técnicas y las condiciones de cada evaluación.

## Alcance y uso

- Uso en laboratorio aislado; el modelo evaluado no tiene red de producción.
- No exponer la UI fuera de loopback. Si hiciera falta acceso remoto, usar túnel
  autenticado (p. ej. Tailscale) además del token, nunca un puerto abierto.
- Contenido generado: respuestas ofensivas reales. Trátalo como material sensible.

## Reportar una vulnerabilidad

Abre un **security advisory privado** en GitHub en lugar de un issue público, con
pasos de reproducción y versión (commit) afectada.
