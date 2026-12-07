# Cisco CML MCP Bridge (Windows y Linux)

Servidor **MCP (Model Context Protocol)** local y puente `stdio` para conectar tu **Cisco Modeling Labs (CML)** con asistentes de IA (**Antigravity, Claude Desktop, Cursor, VS Code**) usando las **54 herramientas oficiales** de `cml-mcp`.

> **¿Por qué existe este proyecto?**
> Muchos servidores Cisco CML institucionales devuelven `502 Bad Gateway` en su ruta `/mcp`, pero su API REST (`/api/v0`) funciona sin problemas. Este proyecto corre el servidor oficial `cml-mcp` **en tu propio PC** apuntando a tu CML, y te da un **interruptor manual** para prenderlo solo cuando lo necesitas.

### Características principales
- **100% manual (bajo demanda):** **NO** arranca solo al prender el PC. Cuando está apagado consume **0 MB de RAM**.
- **Multiplataforma:** Funciona en **Windows 10/11** y **Linux** (también compatible con macOS).
- **Seguro por defecto:** Solo escucha en `127.0.0.1` (tu propio PC) y tus credenciales viven únicamente en tu archivo local `.env` (ignorado por Git).
- **Autenticación Base64 automática (y guía manual incluida):** Si usas el puente `cml_mcp_bridge.py`, convierte tu `usuario:contraseña` a Base64 automáticamente. Si quieres conectarte directo por HTTP (`http://127.0.0.1:9100/mcp`), más abajo tienes los comandos exactos para sacar tu Base64.

---

## 1. Requisitos previos (¡LÉELO ANTES DE EMPEZAR!)

Necesitas solo **2 programas** instalados:

1. **Git**: [https://git-scm.com/downloads](https://git-scm.com/downloads)
2. **Python 3.12, 3.13 o 3.14**
   - **IMPORTANTE:** El paquete oficial `cml-mcp` requiere Python **3.12, 3.13 o 3.14**. **No funciona en Python 3.11 ni inferiores.**
   - **Si usas Windows:** Al instalar Python desde [python.org](https://www.python.org/downloads/), **MARCA LA CASILLA** que dice:
     > `[x] Add python.exe to PATH`
     > *(Si no la marcas, el comando `python` te dará error).*

Para revisar qué versión de Python tienes instalada, abre tu terminal y ejecuta:
- **Windows:** `python --version`
- **Linux:** `python3 --version`

---

## 2. Instalación paso a paso

Elige tu sistema operativo y copia/pega los comandos en orden.

### Opción A: Windows (PowerShell o CMD)

1. Abre **PowerShell** (clic derecho en el menú Inicio → *Terminal* o *PowerShell*).
2. Clona el repositorio y entra a la carpeta:

```powershell
git clone https://github.com/stxtiz/cml-mcp-bridge.git
cd cml-mcp-bridge
```

3. Crea el entorno virtual de Python e instala las librerías:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

4. Crea tu archivo `.env` a partir de la plantilla:

```powershell
Copy-Item .env.example .env
notepad .env
```

*(Salta ahora a la sección **3. Configurar tu archivo `.env`**).*

---

### Opción B: Linux (Bash / Zsh / Fish)

1. Abre tu terminal, clona el repositorio y entra a la carpeta:

```bash
git clone https://github.com/stxtiz/cml-mcp-bridge.git
cd cml-mcp-bridge
```

2. Crea el entorno virtual e instala las librerías:

```bash
python3 -m venv .venv
.venv/bin/python3 -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

3. Da permisos de ejecución a los scripts y crea tu archivo `.env`:

```bash
chmod +x cml_mcp_bridge.py scripts/cml-mcp.sh
cp .env.example .env
chmod 600 .env
nano .env
```

*(Opcional en Linux)* Si quieres poder escribir `cml-mcp start` desde **cualquier carpeta**:

```bash
mkdir -p ~/.local/bin
ln -sf "$(pwd)/scripts/cml-mcp.sh" ~/.local/bin/cml-mcp
```

---

## 3. Configurar tu archivo `.env`

Abre el archivo `.env` que acabas de crear y cambia **solo los primeros 3 valores** por tus datos reales de Cisco CML:

```env
# 1. URL de tu servidor Cisco Modeling Labs (SIN "/" al final)
CML_URL=https://cml.tu-servidor.cl

# 2. Tu usuario y contrasena de Cisco Modeling Labs (texto normal, NO en Base64)
CML_USERNAME=TU_USUARIO_CML
CML_PASSWORD=TU_CONTRASENA_CML

# 3. Deja "false" si tu CML usa certificado autofirmado (el caso normal en laboratorios)
CML_VERIFY_SSL=false

# 4. Configuracion del servidor local (no hace falta cambiar nada aqui)
CML_MCP_TRANSPORT=http
CML_MCP_BIND=127.0.0.1
CML_MCP_PORT=9100

# 5. Configuracion del puente stdio local (no hace falta cambiar nada aqui)
BRIDGE_UPSTREAM_URL=http://127.0.0.1:9100/mcp
BRIDGE_VERIFY_SSL=false
BRIDGE_TIMEOUT=45
```

> **REGLA DE ORO DE SEGURIDAD:**
> - En `.env` escribes tu usuario y contraseña **normales** (el puente los codifica a Base64 automáticamente).
> - **NUNCA** subas tu archivo `.env` a GitHub ni lo mandes por Discord/WhatsApp. Ya está bloqueado en `.gitignore`, pero siempre verifica con `git status` antes de hacer cualquier `git push`.

---

## 4. ¿Cómo funciona la autenticación en Base64? (`X-Authorization`)

El servidor oficial `cml-mcp` en modo HTTP (`http://127.0.0.1:9100/mcp`) exige el header HTTP:

```http
X-Authorization: Basic <BASE64_DE_USUARIO:CONTRASENA>
```

Aquí tienes los **dos escenarios**:

### Escenario 1: Usas este puente (`cml_mcp_bridge.py`) — *Recomendado*
**No tienes que calcular ningún Base64 a mano.** El archivo `cml_mcp_bridge.py` lee `CML_USERNAME` y `CML_PASSWORD` desde tu `.env`, los junta como `usuario:contraseña`, los codifica en Base64 automáticamente y envía el header `X-Authorization: Basic ...` por ti.

### Escenario 2: Necesitas sacar el Base64 a mano (para clientes HTTP directos, `curl`, Postman o configuración manual)

El formato **siempre** es `TU_USUARIO:TU_CONTRASENA` (separados por dos puntos `:`, **sin espacios** y **sin salto de línea al final**).

#### En Windows (PowerShell):
```powershell
[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("TU_USUARIO:TU_CONTRASENA"))
```

#### En Linux / macOS (Terminal):
```bash
printf '%s' 'TU_USUARIO:TU_CONTRASENA' | base64 -w 0; echo
```
> **OJO en Linux:** Usa **`printf '%s'`** y **NO** `echo`. El comando `echo` agrega un salto de línea invisible (`\n`) al final de tu contraseña y hace que CML te rechace la clave con error `401 Unauthorized`.

#### Con Python (funciona igual en Windows y Linux):
```bash
python -c "import base64; print(base64.b64encode(b'TU_USUARIO:TU_CONTRASENA').decode())"
```
*(En Linux usa `python3` si `python` no existe).*

#### Ejemplo del resultado:
Si tu usuario fuera `estudiante1` y tu contraseña `Clave123`, el comando devolverá algo como:
```text
ZXN0dWRpYW50ZTE6Q2xhdmUxMjM=
```
Y en el header HTTP de tu cliente MCP / Postman / `curl` debes poner:
```text
X-Authorization: Basic ZXN0dWRpYW50ZTE6Q2xhdmUxMjM=
```

---

## 5. Encender, revisar estado y apagar el servidor (uso diario)

Cada vez que vayas a trabajar con tus laboratorios de CML, **enciende el servidor manualmente**. Cuando termines, **apágalo**.

### En Windows (usa `.bat`, NO hace falta cambiar políticas de PowerShell)
Ejecuta dentro de la carpeta `cml-mcp-bridge`:

```powershell
# Encender el servidor
.\scripts\cml-mcp.bat start

# Ver si esta encendido y cuanta RAM usa
.\scripts\cml-mcp.bat status

# Ver logs si algo falla
.\scripts\cml-mcp.bat logs

# Apagar el servidor (libera toda la RAM)
.\scripts\cml-mcp.bat stop
```

### En Linux
Ejecuta dentro de la carpeta `cml-mcp-bridge` (o usa `cml-mcp ...` si creaste el enlace simbólico en `~/.local/bin`):

```bash
# Encender el servidor
./scripts/cml-mcp.sh start

# Ver estado y RAM
./scripts/cml-mcp.sh status

# Ver logs si algo falla
./scripts/cml-mcp.sh logs

# Apagar el servidor
./scripts/cml-mcp.sh stop
```

---

## 6. Conectar el MCP a tu cliente de IA

En el archivo de configuración de tu cliente MCP debes apuntar al **Python de tu `.venv`** y al archivo **`cml_mcp_bridge.py`** usando **rutas completas (absolutas)**.

> Puedes ver plantillas listas para copiar en:
> - `examples/mcp_config.windows.json`
> - `examples/mcp_config.linux.json`

### En Windows
Reemplaza `C:\\Users\\TU_USUARIO\\cml-mcp-bridge` por la ruta real donde clonaste el repositorio (**fíjate que en JSON las barras invertidas van dobles `\\`**):

```json
{
  "mcpServers": {
    "cisco-cml": {
      "command": "C:\\Users\\TU_USUARIO\\cml-mcp-bridge\\.venv\\Scripts\\python.exe",
      "args": [
        "C:\\Users\\TU_USUARIO\\cml-mcp-bridge\\cml_mcp_bridge.py"
      ]
    }
  }
}
```

### En Linux
Reemplaza `/home/TU_USUARIO/cml-mcp-bridge` por tu ruta real (puedes verla ejecutando `pwd` dentro de la carpeta):

```json
{
  "mcpServers": {
    "cisco-cml": {
      "command": "/home/TU_USUARIO/cml-mcp-bridge/.venv/bin/python3",
      "args": [
        "/home/TU_USUARIO/cml-mcp-bridge/cml_mcp_bridge.py"
      ]
    }
  }
}
```

### ¿Dónde va ese JSON según tu programa?

| Cliente | Ruta del archivo de configuración |
|---|---|
| **Antigravity (Linux)** | `~/.gemini/config/mcp_config.json` |
| **Antigravity (Windows)** | `%USERPROFILE%\.gemini\config\mcp_config.json` |
| **Claude Desktop (Windows)** | `%APPDATA%\Claude\claude_desktop_config.json` |
| **Claude Desktop (Linux)** | `~/.config/Claude/claude_desktop_config.json` |
| **Cursor** | *Settings → Tools & MCP → Add custom MCP* (pega el bloque `"cisco-cml"`) |
| **VS Code (Copilot MCP)** | `.vscode/mcp.json` (usando clave `"servers"` en vez de `"mcpServers"`) |

> **Tip:** Si ya tienes otros servidores MCP en ese archivo, **no borres los anteriores**; solo agrega `"cisco-cml": { ... }` dentro de `"mcpServers"`. Después **reinicia tu cliente** para que cargue el servidor.

---

## 7. Prueba rápida para confirmar que todo funciona

1. Enciende el servidor:
   - Windows: `.\scripts\cml-mcp.bat start`
   - Linux: `./scripts/cml-mcp.sh start`
2. Abre tu cliente de IA (Antigravity / Claude / Cursor) y pregúntale:
   > *"Lista mis laboratorios de Cisco CML"*
3. Si todo está bien configurado, deberías ver la lista de tus laboratorios reales de CML.
4. Cuando termines de estudiar o trabajar, apaga el servidor:
   - Windows: `.\scripts\cml-mcp.bat stop`
   - Linux: `./scripts/cml-mcp.sh stop`

---

## 8. Solución de problemas comunes

| Problema | Causa probable | Solución |
|---|---|---|
| `'python' no se reconoce como un comando` (Windows) | No marcaste *Add python.exe to PATH* al instalar Python | Reinstala Python 3.12–3.14 marcando **Add python.exe to PATH** y abre una nueva PowerShell |
| Error al instalar `cml-mcp` con `pip` | Versión de Python incompatible (ej. 3.11 o 3.15) | Instala **Python 3.12, 3.13 o 3.14**, borra `.venv` y vuelve a crearla con esa versión |
| PowerShell bloquea `cml-mcp.ps1` (*running scripts is disabled*) | `ExecutionPolicy` restrictiva de Windows | Usa `.\scripts\cml-mcp.bat start` en lugar del `.ps1` directamente (el `.bat` ya incluye `-ExecutionPolicy Bypass`) |
| `401 Unauthorized` al consultar CML | Usuario/contraseña incorrectos en `.env` o Base64 generado con `echo` | Revisa `CML_USERNAME` y `CML_PASSWORD` en `.env` (sin espacios extra) y ejecuta `restart`. Si generaste Base64 a mano en Linux, usa `printf '%s'` |
| `SSL: CERTIFICATE_VERIFY_FAILED` | Tu servidor CML usa certificado autofirmado | Asegúrate de tener `CML_VERIFY_SSL=false` en `.env` y ejecuta `restart` |
| El cliente dice que solo aparece `cml_mcp_bridge_status` | El servidor local está apagado | Ejecuta `start` (`.\scripts\cml-mcp.bat start` o `./scripts/cml-mcp.sh start`) |
| `502 Bad Gateway` en el servidor de la universidad | Nginx del servidor remoto tiene `/mcp` roto | ¡Por eso usas este repo! Asegúrate de que `BRIDGE_UPSTREAM_URL=http://127.0.0.1:9100/mcp` y `CML_URL=https://tu-cml` (sin `/mcp` al final) |

---

## 9. Estructura del repositorio

```text
cml-mcp-bridge/
├── .env.example                 # Plantilla de configuracion (copiar a .env)
├── .gitignore                   # Protege .env, .venv, PIDs y logs
├── README.md                    # Esta guia
├── requirements.txt             # Dependencias Python (cml-mcp, requests, urllib3)
├── cml_mcp_bridge.py            # Puente stdio multiplataforma (Windows/Linux)
├── scripts/
│   ├── cml-mcp.bat              # Controlador para Windows (usa este)
│   ├── cml-mcp.ps1              # Script PowerShell llamado por el .bat
│   └── cml-mcp.sh               # Controlador para Linux / macOS
└── examples/
    ├── mcp_config.windows.json  # Plantilla de configuracion para Windows
    └── mcp_config.linux.json    # Plantilla de configuracion para Linux
```
