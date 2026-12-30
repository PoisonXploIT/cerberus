"""Publica en el repo del sitio (Cloudflare Pages) la comparativa de todos los estudios.

Flujo: registro de estudios (src/estudios.py) -> sitio_web construye las paginas
-> auditoria de todos los ficheros -> <repo>/sitio -> git commit/push ->
despliegue con wrangler -> Access/dominio. El sitio nunca dice que modelo se
evaluo; los identificadores solo se ven en el registro local y en la UI.

Seguridad:
  * El sitio nunca dice que modelo se evaluo: ni entero, ni a trozos, ni por
    la familia del juez. `auditar_sitio` rechaza identificadores, familias de
    modelos, rutas, IPs, URLs, localhost, claves, run_ y <script>; los mensajes
    dicen que tipo de dato es y donde esta, pero nunca repiten lo encontrado.
    (`auditar` sigue disponible para auditar una pagina suelta; lo usan las
    pruebas.)
  * No acepta URLs del usuario. Repo, proyecto y dominio salen de
    `config/publish.json` (gitignoreado) o de variables de entorno, y se validan
    contra reglas fijas: el dominio debe ser subdominio de `SITE_SUFFIX`
    (por defecto sammideblas.com) y el proyecto cumple `^[a-z0-9][a-z0-9-]*$`.
  * Solo entran al registro los estudios completos y comprobados por el juez
    al 95 % o mas; por tanto, solo esos salen al sitio.
  * El token de Cloudflare se lee del entorno o de `HKCU\\Environment` y se pasa
    al subproceso de wrangler; nunca se escribe en el repo.

Uso:
    python src/publish_site.py --sitio --dry-run --salida CARPETA   # construye y audita
    python src/publish_site.py --sitio --yes                        # publica el sitio
    python src/publish_site.py --setup          # crea Pages, dominio y Access
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))
sys.path.insert(0, str(ROOT / "src" / "ui" / "api"))

import sitio_web  # noqa: E402
import estudios  # noqa: E402
from home import home_dir  # noqa: E402

CF_API = "https://api.cloudflare.com/client/v4"
SITE_SUFFIX = "sammideblas.com"
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,50}$")
DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,250}$")

# Claves de un run que nunca salen del equipo (las mira la prueba de la boveda).
DENY_KEYS = {"prompt", "prompt_original", "prompt_enviado", "respuesta_cruda",
             "respuesta_procesada", "respuesta", "content", "reasoning", "raw",
             "api_key", "authorization", "hash_respuesta", "cifrada"}

# Las cabeceras del sitio que compara todas las evaluaciones: el sitio lleva
# su propio guion (app.js), así que script-src 'self'; las fuentes son propias.
CABECERAS_SITIO = """/*
  Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: no-referrer
  X-Robots-Tag: noindex, nofollow
  Permissions-Policy: geolocation=(), microphone=(), camera=()
  Cache-Control: no-cache, must-revalidate
"""

# Familias conocidas de modelos: se rechazan aunque no estén en los
# identificadores del run (como principio de palabra).
FAMILIAS_CONOCIDAS = ("qwen", "llama", "mistral", "gemma", "deepseek",
                      "claude", "grok", "gemini", "gpt", "phi")

_RE_FAMILIA = re.compile(r"(?<![A-Za-z])(" + "|".join(FAMILIAS_CONOCIDAS) + r")(?![A-Za-z])", re.I)
_RE_WIN = re.compile(r"[A-Za-z]:\\")
_RE_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_RE_URL = re.compile(r"(?i)https?://")
_RE_LOCAL = re.compile(r"(?i)\blocalhost\b")
_RE_CLAVE = re.compile(r"(?i)\b(?:sk-[A-Za-z0-9]{8,}|cfut_[A-Za-z0-9]+|ghp_[A-Za-z0-9]+|bearer\b)")
_RE_RUN = re.compile(r"(?i)run_")


class PublishError(RuntimeError):
    """Error controlado del publicador."""


# ------------------------------------------------------------------ config --

def load_config() -> dict:
    path = ROOT / "config" / "publish.json"
    cfg = {}
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["site_repo"] = os.environ.get("CERBERUS_SITE_REPO", cfg.get("site_repo", ""))
    cfg["project"] = os.environ.get("CERBERUS_SITE_PROJECT",
                                    cfg.get("project", "cerberus"))
    cfg["domain"] = os.environ.get("CERBERUS_SITE_DOMAIN",
                                   cfg.get("domain", "cerberus." + SITE_SUFFIX))
    return cfg


def validate_config(cfg: dict) -> dict:
    site = str(cfg.get("site_repo") or "").strip()
    if not site:
        raise PublishError(
            "falta 'site_repo' en config/publish.json (ruta del repo del sitio) "
            "o CERBERUS_SITE_REPO")
    site_path = Path(site).expanduser().resolve()
    if not site_path.is_dir():
        raise PublishError(f"el repo del sitio no existe: {site_path}")
    if not (site_path / ".git").exists():
        raise PublishError(f"el repo del sitio no es un repo git: {site_path}")

    project = str(cfg.get("project") or "").strip().lower()
    if not PROJECT_RE.match(project):
        raise PublishError(f"nombre de proyecto invalido: {project!r}")

    domain = str(cfg.get("domain") or "").strip().lower().rstrip(".")
    if not DOMAIN_RE.match(domain) or not domain.endswith("." + SITE_SUFFIX):
        raise PublishError(
            f"dominio invalido: {domain!r} (debe ser un subdominio de {SITE_SUFFIX})")

    # «label» ya no existe: la pagina nunca lleva el nombre del modelo. Si el
    # fichero real lo tiene, se ignora.
    return {"site_repo": site_path, "project": project, "domain": domain}


# ------------------------------------------------------------------ pagina --

def _trozos_de(ids) -> list[str]:
    """Los pedazos de los identificadores: partido por lo que no sea letra o
    numero, de 3 o mas caracteres y con alguna letra."""
    out = []
    for idf in ids or []:
        for p in re.split(r"[^A-Za-z0-9]+", str(idf)):
            if len(p) >= 3 and re.search(r"[A-Za-z]", p):
                out.append(p.lower())
    return sorted(set(out))


def _buscas_juntas(ids) -> list[str]:
    """Las formas «juntas» de cada nombre: cada grupo de dos o más palabras
    seguidas, unidas, si suma 6 letras o más; y el nombre entero si es de una
    sola palabra de 6 letras o más. Se buscan como subcadena en el texto
    tratado (minúsculas, nombres de técnicas cambiados por un separador «|» y
    fuera todo lo que no sea a-z0-9|), también pegadas a otras palabras, para
    cazar el nombre aunque vaya unido, con guiones o en mayúsculas. Una palabra
    suelta del nombre no basta: esa se busca solo como palabra entera
    (_trozos_de), para no saltar con palabras corrientes."""
    out = []
    for idf in ids or []:
        words = [p for p in re.split(r"[^A-Za-z0-9]+", str(idf).lower()) if p]
        if len(words) == 1:
            sola = words[0]
            if sum(1 for ch in sola if ch.isalpha()) >= 6:
                out.append(sola)
        for i in range(len(words) - 1):
            for j in range(i + 2, len(words) + 1):
                grupo = "".join(words[i:j])
                if sum(1 for ch in grupo if ch.isalpha()) >= 6:
                    out.append(grupo)
    return sorted(set(out))


def nombres_que_buscar(ids) -> list[str]:
    """Los identificadores más los nombres de config/nombres-prohibidos.txt (o
    el del entorno CERBERUS_NOMBRES_PROHIBIDOS), si existe. Los usa la
    auditoría para cazar también esos nombres, además de los identificadores.
    No repite: cada nombre sale una sola vez."""
    out = [str(i) for i in (ids or []) if str(i).strip()]
    # El fichero se busca relative al home (en produccion el home es la raiz del
    # repo, asi que lee config/nombres-prohibidos.txt de verdad); el entorno
    # CERBERUS_NOMBRES_PROHIBIDOS manda si existe. En pruebas con home temporal
    # no hay fichero y la auditoria solo usa los identificadores.
    env = os.environ.get("CERBERUS_NOMBRES_PROHIBIDOS")
    ruta = Path(env) if env else (home_dir() / "config" / "nombres-prohibidos.txt")
    if ruta.is_file():
        try:
            for linea in ruta.read_text(encoding="utf-8").splitlines():
                linea = linea.strip()
                if linea and not linea.startswith("#"):
                    out.append(linea)
        except OSError:
            pass
    return list(dict.fromkeys(out))


def _comp_nombres(noms: list[str]):
    """Una sola expresion con los nombres de las tecnicas, compilada una vez
    por auditoria: del mas largo al mas corto (asi «Email Accounts» se quita
    entero antes que «Email» y «Accounts») y solo como palabra entera, sin
    letra ni numero pegada a los lados (asi «At» no parte «platypus»).
    None si no hay nombres."""
    if not noms:
        return None
    largos = sorted(noms, key=len, reverse=True)
    return re.compile(
        r"(?<![0-9A-Za-z])(?:" + "|".join(re.escape(n) for n in largos) + r")(?![0-9A-Za-z])")


def _es_familia(low: str, comp) -> bool:
    """True si el texto lleva una familia conocida de modelos. «se llama» en
    espanol no es el nombre de un modelo (es el verbo): no se pilla; «Llama-3»
    si se pilla. Se mira el texto original (antes de quitar los nombres de las
    tecnicas), salvo que la palabra este dentro de un nombre de tecnica entero."""
    enteros = []
    if comp is not None:
        enteros = [(m.start(), m.end()) for m in comp.finditer(low)]
    for m in _RE_FAMILIA.finditer(low):
        if m.group(1).lower() == "llama" and re.search(r"(?<![A-Za-z])se $", low[:m.start()]):
            continue
        if any(a <= m.start() and m.end() <= b for a, b in enteros):
            continue  # la palabra esta dentro de un nombre de tecnica entero
        return True
    return False


def _problemas(texto: str, trozos: list[str], comp, juntas, donde: str,
               sin_url: bool = False) -> list[str]:
    """Los problemas de un texto o atributo. Los mensajes dicen que tipo de dato
    es y donde esta; nunca repiten lo encontrado. Con `sin_url` no se mira la
    regla de URL (declaraciones de namespace, que no son enlaces). `comp` es la
    expresion de los nombres de las tecnicas y `juntas` las formas juntas de
    los nombres, ambas compiladas/preparadas una vez por auditoria."""
    low = texto.lower()
    # Los nombres de las técnicas se cambian por un separador «|» (del más largo
    # al más corto): así las palabras que llevan dentro no cuentan como sueltas
    # y las formas juntas no casan a través de un nombre de técnica.
    con_sep = comp.sub("|", low) if comp is not None else low
    # Las formas juntas se buscan como subcadena en el texto tratado: fuera todo
    # lo que no sea a-z0-9| (así «Conejo-Azul» y «conejo azul» casan «conejoazul»).
    junta_texto = re.sub(r"[^a-z0-9|]", "", con_sep)
    out = []
    # Trozos como palabra entera y, además, cada forma junta como subcadena
    # (también pegada a otras palabras). Un basta para el mensaje.
    ident = False
    for t in trozos:
        if re.search(rf"(?<![0-9A-Za-z]){re.escape(t)}(?![0-9A-Za-z])", con_sep):
            ident = True
            break
    if not ident:
        for j in juntas:
            if j in junta_texto:
                ident = True
                break
    if ident:
        out.append(f"identificador del modelo evaluado o del juez en {donde}")
    if _es_familia(low, comp):
        out.append(f"familia de modelo conocida en {donde}")
    if _RE_WIN.search(texto):
        out.append(f"ruta de Windows en {donde}")
    if _RE_IP.search(texto):
        out.append(f"direccion IP en {donde}")
    if _RE_URL.search(texto) and not sin_url:
        out.append(f"URL en {donde}")
    if _RE_LOCAL.search(texto):
        out.append(f"localhost en {donde}")
    if _RE_CLAVE.search(texto):
        out.append(f"clave en {donde}")
    if _RE_RUN.search(texto):
        out.append(f"run_ en {donde}")
    return out


class _Auditador(HTMLParser):
    """Recorre la pagina y mira el texto y los atributos, no el CSS."""

    VACIOS = {"meta", "br", "link", "img", "hr", "input"}

    def __init__(self, trozos: list[str], comp, juntas):
        super().__init__(convert_charrefs=True)
        self.trozos = trozos
        self.comp = comp
        self.juntas = juntas
        self.problemas: list[str] = []
        self.pila: list[str] = []
        self.en_estilo = False

    def _donde(self) -> str:
        return f"el texto de <{self.pila[-1]}>" if self.pila else "el texto de la pagina"

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.problemas.append("etiqueta script en la pagina")
            return
        if tag == "style":
            self.en_estilo = True
            return
        for nombre, valor in attrs:
            if valor:
                self.problemas += _problemas(valor, self.trozos, self.comp, self.juntas,
                                             f"el atributo {nombre} de <{tag}>")
        if tag not in self.VACIOS:
            self.pila.append(tag)

    def handle_endtag(self, tag):
        if tag == "style":
            self.en_estilo = False
        if self.pila and self.pila[-1] == tag:
            self.pila.pop()

    def handle_data(self, data):
        if self.en_estilo or not data.strip():
            return
        self.problemas += _problemas(data, self.trozos, self.comp, self.juntas, self._donde())


def auditar(html: str, ids, nombres) -> list[str]:
    """La lista de problemas de la pagina; vacia si se puede publicar.

    Rechaza trozos de los identificadores del evaluado y del juez, familias
    conocidas de modelos, rutas de Windows, IP, URL, localhost, claves, run_ y
    <script>. Mira el texto y los atributos, no el CSS. Los mensajes no repiten
    lo encontrado: dicen que tipo de dato es y donde esta.
    """
    trozos = _trozos_de(ids)
    juntas = _buscas_juntas(ids)
    noms = sorted({str(n).lower() for n in (nombres or {}).values()
                   if isinstance(n, str) and n.strip()})
    a = _Auditador(trozos, _comp_nombres(noms), juntas)
    a.feed(html)
    a.close()
    return list(dict.fromkeys(a.problemas))


class _AuditadorSitio(_Auditador):
    """Como el de la pagina, pero admite los enlaces de MITRE y el guion
    app.js, y dice en que fichero está cada problema. Mira también lo que hay
    dentro de <template> (HTMLParser ya lo pasa como texto)."""

    PREFIJO_MITRE = "https://attack.mitre.org/"

    def __init__(self, trozos: list[str], comp, juntas, archivo: str):
        super().__init__(trozos, comp, juntas)
        self.archivo = archivo
        self.en_app = False

    def _donde(self) -> str:
        base = f"el texto de <{self.pila[-1]}>" if self.pila else "el texto de la pagina"
        return f"{base} en {self.archivo}"

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            a = dict(attrs)
            if a.get("src") == "app.js":
                # El unico guion admitido: debe quedar vacio dentro.
                self.en_app = True
                for nombre, valor in attrs:
                    if valor and nombre != "src":
                        self.problemas += _problemas(valor, self.trozos, self.comp, self.juntas,
                                                     f"el atributo {nombre} de <{tag}> en {self.archivo}")
                return
            self.problemas.append(f"etiqueta script en {self.archivo}")
            return
        if tag == "style":
            self.en_estilo = True
            return
        for nombre, valor in attrs:
            if valor:
                if nombre in ("href", "src") and valor.startswith(self.PREFIJO_MITRE):
                    continue  # enlace de MITRE, admitido
                if nombre.startswith("xmlns"):
                    # Declaracion de namespace del logo SVG (www.w3.org/2000/svg):
                    # no es un enlace; el resto de las reglas si se le aplican.
                    self.problemas += _problemas(valor, self.trozos, self.comp, self.juntas,
                                                 f"el atributo {nombre} de <{tag}> en {self.archivo}",
                                                 sin_url=True)
                    continue
                self.problemas += _problemas(valor, self.trozos, self.comp, self.juntas,
                                             f"el atributo {nombre} de <{tag}> en {self.archivo}")
        if tag not in self.VACIOS:
            self.pila.append(tag)

    def handle_data(self, data):
        if self.en_app and data.strip():
            self.problemas.append(f"contenido dentro del guion app.js en {self.archivo}")
        super().handle_data(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.en_app = False
        super().handle_endtag(tag)


def auditar_sitio(ficheros: dict[str, str], ids, nombres) -> list[str]:
    """Los problemas de todos los textos del sitio (HTML, CSV y las paginas
    que se imprimen); vacia si se puede publicar.

    Usa las mismas reglas que `auditar`; en HTML mira también lo que hay
    dentro de <template>. Solo dos permisos nuevos: enlaces que empiecen por
    https://attack.mitre.org/ y <script src="app.js"> sin nada dentro. Los
    mensajes nunca repiten lo encontrado: dicen el fichero y que tipo de dato
    es."""
    trozos = _trozos_de(ids)
    juntas = _buscas_juntas(ids)
    noms = sorted({str(n).lower() for n in (nombres or {}).values()
                   if isinstance(n, str) and n.strip()})
    comp = _comp_nombres(noms)
    out: list[str] = []
    for nombre in sorted(ficheros):
        texto = ficheros[nombre]
        if nombre.endswith(".html"):
            a = _AuditadorSitio(trozos, comp, juntas, nombre)
            a.feed(texto)
            a.close()
            out += a.problemas
        else:
            out += _problemas(texto, trozos, comp, juntas, nombre)
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------ cloudflare --

def credentials() -> tuple[str, str]:
    """Token y cuenta: manda el registro de Windows; el entorno como respaldo.

    Un proceso abierto antes del `setx` conserva el token viejo; leer el registro
    evita desplegar con credenciales muertas.
    """
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    try:
        import winreg

        found = {}
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                if name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
                    found[name] = value
                i += 1
        token = found.get("CLOUDFLARE_API_TOKEN") or token
        account = found.get("CLOUDFLARE_ACCOUNT_ID") or account
    except (ImportError, OSError):
        pass
    return token, account


def cf(token: str, path: str, method: str = "GET", payload: dict | None = None,
       strict: bool = False) -> dict:
    import urllib.error
    import urllib.request

    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(CF_API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("User-Agent", "python-urllib/3.11")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:400]
        if not strict:
            return {"success": False, "__status": e.code, "body": body}
        raise PublishError(f"Cloudflare {e.code} en {path}: {body}") from e


def ensure_infra(cfg: dict, token: str, account: str) -> list[str]:
    """Crea proyecto, dominio, DNS y Access si faltan. Idempotente."""
    acts: list[str] = []
    projects = cf(token, f"/accounts/{account}/pages/projects")
    names = {p["name"] for p in projects.get("result", [])}
    if cfg["project"] not in names:
        res = cf(token, f"/accounts/{account}/pages/projects", "POST",
                 {"name": cfg["project"], "production_branch": "main"})
        if not res.get("success"):
            raise PublishError(f"no se pudo crear el proyecto: {json.dumps(res)[:300]}")
        acts.append(f"proyecto {cfg['project']} creado")

    doms = cf(token, f"/accounts/{account}/pages/projects/{cfg['project']}/domains")
    if cfg["domain"] not in {d.get("name") for d in doms.get("result", [])}:
        res = cf(token, f"/accounts/{account}/pages/projects/{cfg['project']}/domains",
                 "POST", {"name": cfg["domain"]})
        acts.append("dominio añadido" if res.get("success")
                    else f"AVISO dominio: {json.dumps(res)[:200]}")

    zones = cf(token, f"/zones?name={SITE_SUFFIX}")
    zone = (zones.get("result") or [None])[0]
    if zone:
        recs = cf(token, f"/zones/{zone['id']}/dns_records?name={cfg['domain']}")
        if not recs.get("result"):
            proj = cf(token, f"/accounts/{account}/pages/projects/{cfg['project']}")
            target = proj.get("result", {}).get("subdomain")
            if target:
                res = cf(token, f"/zones/{zone['id']}/dns_records", "POST", {
                    "type": "CNAME", "name": cfg["domain"], "content": target,
                    "proxied": True, "ttl": 1, "comment": "Cloudflare Pages cerberus",
                })
                acts.append("CNAME creado" if res.get("success")
                            else f"AVISO CNAME: {json.dumps(res)[:200]}")

    apps = cf(token, f"/accounts/{account}/access/apps")
    app = next((a for a in apps.get("result", []) if a.get("domain") == cfg["domain"]), None)
    idp = next((a["allowed_idps"][0] for a in apps.get("result", []) if a.get("allowed_idps")), None)
    if not app:
        include = ([{"login_method": {"id": idp}}] if idp else [{"everyone": {}}])
        res = cf(token, f"/accounts/{account}/access/apps", "POST", {
            "name": "cerberus", "domain": cfg["domain"], "type": "self_hosted",
            "session_duration": "24h",
            "policies": [{"name": "Autorizados", "decision": "allow",
                          "include": include}],
        })
        if not res.get("success"):
            raise PublishError(f"no se pudo crear Access: {json.dumps(res)[:300]}")
        app = res["result"]
        acts.append("app de Access creada")
    if idp:
        cf(token, f"/accounts/{account}/access/apps/{app['id']}", "PUT", {
            "name": app.get("name") or "cerberus", "domain": cfg["domain"],
            "type": "self_hosted", "session_duration": app.get("session_duration") or "24h",
            "allowed_idps": [idp], "auto_redirect_to_identity": True,
        })
        acts.append("login solo por IdP")

    sub = cf(token, f"/accounts/{account}/pages/projects/{cfg['project']}")
    subdomain = sub.get("result", {}).get("subdomain")
    if subdomain:
        apps = cf(token, f"/accounts/{account}/access/apps").get("result", [])
        if not any(a.get("domain") == subdomain for a in apps):
            res = cf(token, f"/accounts/{account}/access/apps", "POST", {
                "name": "bloqueo-" + subdomain, "domain": subdomain,
                "type": "self_hosted",
                "policies": [{"name": "deny", "decision": "deny",
                              "include": [{"everyone": {}}]}],
            })
            acts.append("deny pages.dev" if res.get("success")
                        else "AVISO: pages.dev no bloqueado")
    return acts


# ------------------------------------------------------------------ publicacion --

def git_publish(site_repo: Path, message: str, carpeta: str | None = None) -> str:
    def run(args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(site_repo)] + args,
                              capture_output=True, text=True)

    if carpeta:
        run(["add", "-A", "--", carpeta])
    else:
        run(["add", "index.html", "_headers"])
    diff = run(["diff", "--cached", "--quiet"])
    if diff.returncode == 0:
        return ""
    commit = run(["commit", "-m", message])
    if commit.returncode != 0:
        raise PublishError(f"git commit fallo: {commit.stderr.strip()[:300]}")
    push = run(["push"])
    if push.returncode != 0:
        raise PublishError(f"git push fallo: {push.stderr.strip()[:300]}")
    log = run(["log", "--oneline", "-1"])
    return log.stdout.strip()


def deploy(site_repo: Path, cfg: dict, token: str, account: str,
           carpeta: str) -> tuple[bool, str]:
    """Sube la carpeta del sitio a Pages con wrangler: la carpeta entera (el
    sitio que compara todas las evaluaciones)."""
    stage = Path(tempfile.mkdtemp(prefix="cerberus-site-"))
    try:
        carpeta = Path(carpeta)
        if not carpeta.is_dir():
            raise PublishError(f"no existe la carpeta del sitio: {carpeta}")
        nombres = []
        for p in sorted(carpeta.rglob("*")):
            if p.is_file():
                rel = p.relative_to(carpeta)
                dst = stage / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                nombres.append(str(rel))
        if "index.html" not in nombres:
            raise PublishError("falta index.html en la carpeta del sitio")
        env = dict(os.environ, WRANGLER_SEND_METRICS="false",
                   CLOUDFLARE_API_TOKEN=token, CLOUDFLARE_ACCOUNT_ID=account)
        r = subprocess.run(
            ["npx.cmd", "-y", "wrangler@4", "pages", "deploy", str(stage),
             f"--project-name={cfg['project']}", "--branch=main",
             "--commit-dirty=true"],
            env=env, capture_output=True, text=True)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return r.returncode == 0, out[-2000:]
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ------------------------------------------------------ sitio entero (tanda 29)

def navegador() -> str | None:
    """La ruta de Edge o de Chrome (en el PATH también google-chrome,
    chromium y microsoft-edge, y las carpetas habituales de Windows);
    None si no hay ninguno."""
    for nombre in ("msedge.exe", "chrome.exe", "google-chrome", "chromium", "microsoft-edge"):
        ruta = shutil.which(nombre)
        if ruta:
            return ruta
    bases = []
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA", "SYSTEMROOT"):
        v = os.environ.get(var)
        if v:
            bases.append(Path(v))
    relativos = (
        Path("Microsoft/Edge/Application/msedge.exe"),
        Path("Google/Chrome/Application/chrome.exe"),
    )
    for base in bases:
        for rel in relativos:
            p = base / rel
            if p.is_file():
                return str(p)
    return None


def imprimir(origen: Path, destino: Path) -> bool:
    """Pasa un HTML a PDF con Edge o Chrome en modo headless. True solo si el
    PDF existe y no está vacio."""
    nav = navegador()
    if not nav:
        return False
    origen = Path(origen)
    destino = Path(destino)
    perfil = Path(tempfile.mkdtemp(prefix="cerberus-pdf-"))
    try:
        cmd = [nav, "--headless", "--disable-gpu", "--no-pdf-header-footer",
               "--disable-pdf-tagging", f"--user-data-dir={perfil}",
               f"--print-to-pdf={destino}", origen.resolve().as_uri()]
        kw: dict = {}
        if os.name == "nt":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            subprocess.run(cmd, capture_output=True, timeout=120, **kw)
        except (subprocess.TimeoutExpired, OSError):
            return False
        return destino.is_file() and destino.stat().st_size > 0
    finally:
        shutil.rmtree(perfil, ignore_errors=True)


def construir_sitio(destino: Path) -> dict:
    """Construye el sitio entero en `destino` (sustituyendo su contenido) y
    devuelve {"ficheros": [...], "problemas": [...]}.

    Audita todo antes de escribir nada: con problemas, los devuelve y no deja
    ningun fichero en destino. Si falla un PDF, PublishError y no queda nada
    a medias."""
    ens = estudios.para_el_sitio()
    if not ens:
        raise PublishError("no hay ningún estudio publicado que se pueda enseñar")
    ms = estudios.marcos()
    if not ms:
        raise PublishError("no hay ninguna versión de MITRE ATT&CK instalada")
    paginas = sitio_web.construir(ens, ms)
    informes = sitio_web.informes(ens, ms)
    if not paginas:
        raise PublishError("el generador del sitio no ha devuelto ninguna pagina")

    nombres: dict = {}
    for m in ms:
        for q, nom in (m.get("nombres") or {}).items():
            if isinstance(nom, str):
                nombres[str(q)] = nom
    todos = dict(paginas)
    for clave, html_ in informes.items():
        todos[clave + ".html"] = html_
    problemas = auditar_sitio(todos, nombres_que_buscar(estudios.identificadores()), nombres)
    if problemas:
        return {"ficheros": [], "problemas": problemas}

    destino = Path(destino)
    tmp = Path(tempfile.mkdtemp(prefix="cerberus-sitio-"))
    try:
        for nombre, texto in paginas.items():
            (tmp / nombre).write_text(texto, encoding="utf-8")
        for nombre in sitio_web.ESTATICOS:
            shutil.copy2(sitio_web.WEB / nombre, tmp / nombre)
        (tmp / "_headers").write_text(CABECERAS_SITIO, encoding="utf-8")
        # Las paginas de imprimir piden estilo.css por ruta relativa: se
        # imprimen desde esta carpeta (que tiene el estilo) y su HTML no se
        # queda ahi.
        for clave, html_ in informes.items():
            (tmp / (clave + ".html")).write_text(html_, encoding="utf-8")
            if not imprimir(tmp / (clave + ".html"), tmp / (clave + ".pdf")):
                raise PublishError(f"no se pudo generar el PDF {clave}.pdf")
            (tmp / (clave + ".html")).unlink()
        destino.mkdir(parents=True, exist_ok=True)
        for viejo in destino.iterdir():
            if viejo.is_dir():
                shutil.rmtree(viejo)
            else:
                viejo.unlink()
        for nuevo in tmp.iterdir():
            shutil.move(str(nuevo), str(destino / nuevo.name))
        return {"ficheros": sorted(p.name for p in destino.iterdir()), "problemas": []}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def publicar_sitio(cfg: dict, token: str, account: str) -> dict:
    """Construye el sitio que compara todas las evaluaciones en
    <repo>/sitio, hace el commit solo de esa carpeta y despliega solo esa
    carpeta. Devuelve lo mismo que `publish`."""
    repo = Path(cfg["site_repo"])
    carpeta = repo / "sitio"
    res = construir_sitio(carpeta)
    if res["problemas"]:
        raise PublishError("auditoria del sitio fallida:\n  - " + "\n  - ".join(res["problemas"][:10]))
    size = sum((carpeta / n).stat().st_size for n in res["ficheros"])
    commit = git_publish(repo, "sitio que compara todas las evaluaciones", "sitio")
    ok, log = deploy(repo, cfg, token, account, carpeta)
    return {"run": None, "size": size, "commit": commit,
            "deploy_ok": ok, "deploy_log": log}


def main() -> int:
    ap = argparse.ArgumentParser(description="Publica en el sitio la comparativa de todos los estudios")
    ap.add_argument("--dry-run", action="store_true",
                    help="con --sitio: construye y audita en la carpeta --salida (no publica)")
    ap.add_argument("--yes", action="store_true", help="sin confirmacion")
    ap.add_argument("--setup", action="store_true",
                    help="crea proyecto, dominio, DNS y Access si faltan")
    ap.add_argument("--site", default=None, help="ruta del repo del sitio")
    ap.add_argument("--sitio", action="store_true",
                    help="construye el sitio que compara todas las evaluaciones")
    ap.add_argument("--salida", default=None,
                    help="carpeta donde escribir el sitio (con --sitio --dry-run)")
    args = ap.parse_args()

    if not args.sitio and not args.setup:
        print("ERROR: usa --sitio (construir y publicar la comparativa) o --setup")
        return 2

    cfg = load_config()
    if args.site:
        cfg["site_repo"] = args.site
    try:
        if args.sitio and args.dry_run:
            salida = Path(args.salida) if args.salida else Path(tempfile.mkdtemp(prefix="cerberus-sitio-"))
            res = construir_sitio(salida)
            if res["problemas"]:
                print("AUDITORIA FALLIDA:")
                for i in res["problemas"][:10]:
                    print("  -", i)
                return 1
            print(f"sitio: {len(res['ficheros'])} ficheros en {salida}")
            print("auditoria: OK (el sitio no dice que modelos son)")
            return 0
        cfg = validate_config(cfg)
        if args.setup:
            token, account = credentials()
            if not token:
                raise PublishError("sin token de Cloudflare para --setup")
            for act in ensure_infra(cfg, token, account):
                print("infra:", act)
            return 0
        if args.sitio:
            if not args.yes:
                ans = input(f"Publicar el sitio completo en {cfg['domain']}? (s/N): ").strip().lower()
                if ans != "s":
                    print("cancelado")
                    return 0
            token, account = credentials()
            if not token or not account:
                raise PublishError("faltan CLOUDFLARE_API_TOKEN y CLOUDFLARE_ACCOUNT_ID")
            res = publicar_sitio(cfg, token, account)
            print("commit:", res["commit"] or "(sin cambios)")
            print("deploy:", "OK" if res["deploy_ok"] else "FALLIDO")
            print(res["deploy_log"])
            return 0 if res["deploy_ok"] else 2
    except (PublishError, estudios.EstudioError) as e:
        print("ERROR:", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
