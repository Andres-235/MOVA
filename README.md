# MOVA

**Control facial accesible para videojuegos mediante visión por computador**

MOVA es una aplicación de escritorio para Windows diseñada para personas con movilidad reducida o cualquier usuario que necesite interactuar con videojuegos sin manos. Utiliza **MediaPipe Face Mesh** para capturar puntos de referencia faciales en tiempo real, traduce gestos calibrados por el jugador en entradas de control con baja latencia y ofrece una interfaz gráfica en **PySide6 (Qt 6)** junto con un catálogo de 5 minijuegos accesibles integrados.

> La especificación técnica, las reglas de negocio y la trazabilidad completa del proyecto se documentan en [`ESPECIFICACION_MOVA.md`](ESPECIFICACION_MOVA.md).

---

## Arquitectura y módulos principales

MOVA sigue una arquitectura desacoplada por capas para que el reconocimiento facial, el mapeo de entradas, los juegos y la persistencia evolucionen de forma independiente:

| Módulo | Responsabilidad |
|---|---|
| `recognition/` | Captura local de cámara, extracción de puntos faciales con MediaPipe Face Mesh, normalización geométrica y clasificación de gestos. |
| `mapping/` | Gestión del puente de entradas, filtros anti-falsos positivos, enfriamiento por flanco y seguimiento de duración de pulsación mantenida (`R7.17`). |
| `games/` | Catálogo de los 5 minijuegos integrados en Pygame bajo un contrato común (`reset`, `handle_event`, `update`, `draw`), con soporte para variantes `standard` y `extended`. |
| `ui/` | Interfaz principal en PySide6 (perfiles, calibración, prueba previa, selector de juegos y ajustes) y overlay flotante de cámara con indicadores minimalistas. |
| `database/` | Persistencia local y sincronización de perfiles, configuraciones, sesiones y puntuaciones en JSON (`scores.json`) y bases de datos relacionales (SQLite / PostgreSQL vía Supabase), segregadas por `(juego, variante)`. |
| `tests/` | Suite de pruebas unitarias y de regresión que congela el comportamiento esperado del modo de evaluación y verifica la solubilidad de niveles (incluyendo verificación BFS de Sokoban). |

---

## Requisitos del sistema

- **Sistema operativo:** Windows 10 (versión 1809 o superior) o Windows 11, **64 bits**.
- **Python:** 3.10 o superior (64 bits).
- **Hardware:** cámara web estándar (720p a 30 fps recomendada) e iluminación frontal estable.
- **Privacidad:** el procesamiento facial es completamente local; no se almacenan fotografías ni se envía video a servidores externos.

---

## Instalación en Windows

Abre una terminal de **PowerShell** y sigue estos pasos:

1. **Clonar el repositorio:**
   ```powershell
   git clone https://github.com/Andres-235/MOVA.git
   cd MOVA
   ```

2. **Crear y activar el entorno virtual (`.venv`):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   > Si PowerShell restringe la ejecución de scripts locales, ejecuta primero:
   > `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

3. **Actualizar `pip` e instalar dependencias:**
   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

---

## Ejecución y pruebas

Con el entorno virtual `.venv` activado en la raíz del proyecto:

### Ejecutar la aplicación
```powershell
python main.py
```

### Ejecutar la suite de pruebas
```powershell
pytest
```

---

## Minijuegos integrados y modos de juego

Todos los minijuegos utilizan el control accesible de **6 entradas** (`↑`, `↓`, `←`, `→`, `A` y `Start`) con tema oscuro e interfaz en español.

### Modos **Estándar** vs. **Extendido**

- **Estándar (`standard`) — Modo de evaluación:**
  - Es el modo en el que **inicia siempre cada sesión**.
  - Mantiene reglas fijas y congeladas mediante pruebas unitarias para garantizar mediciones reproducibles de accesibilidad y reconocimiento de gestos.
  - En pausa aplica estrictamente `R10.17` (solo el gesto de despausar ejecuta acción) y en `Triqui` utiliza únicamente la CPU básica de Nivel 1 (`D-24`).
- **Extendido (`extended`) — Accesibilidad ampliada:**
  - Habilita variantes adicionales por juego y controles de accesibilidad avanzados.
  - Excepción documentada sobre `R10.17`: permite navegar el menú interno y el menú de pausa de 3 opciones mediante gestos faciales por flanco (`↑`/`↓` con enfriamiento mínimo de `400 ms`) y confirmación mantenida configurable (`R7.17`), con guarda de liberación de `A` y confirmación doble al elegir *Reiniciar partida*.
- **Persistencia separada:** Las partidas y récords se almacenan de forma independiente por tupla `(juego, variante)` tanto en `scores.json` como en SQLite/PostgreSQL (`variant`).

### Catálogo de los 5 minijuegos

| Minijuego | Entradas | Modo Estándar (`standard`) | Modo Extendido (`extended`) |
|---|---|---|---|
| **Snake** *(La culebrita)* | `↑ ↓ ← →` + `Start` | Tablero clásico de evaluación. | **3 tamaños** de tablero y **manzana dorada temporal**. |
| **2048** | `↑ ↓ ← →` + `Start` | Tablero clásico `4×4` ideal para medir gestos discretos. | Tableros **`4×4` y `5×5`**, **deshacer hasta 3 veces** y **modo infinito**. |
| **Sokoban** | `↑ ↓ ← →` + `Start` | Niveles base de empuje de cajas sin botón de confirmación. | **15 niveles originales** con **modo hielo** en los niveles 11–15, todos verificados con búsqueda en anchura (**BFS**). |
| **Pong** | `↑ ↓` + `A` + `Start` | Partido clásico de reacción con 2 direcciones. | **3 modos** de juego con **parachoques deterministas**. |
| **Triqui** *(Tres en raya)* | `↑ ↓ ← →` + `A` mantenida + `Start` | Tablero `3×3`, cursor direccional, confirmación mantenida (`600 ms`) y **CPU Nivel 1 simple** (sin Minimax). | **3 niveles de dificultad**, con **Minimax al 85 %** únicamente como **Nivel 3 opcional**. |

---

## Documentación y especificación

Para consultar requisitos funcionales y no funcionales, reglas de calibración, presupuestos de latencia/recursos, decisiones cerradas (`D-xx`) y la especificación detallada de los minijuegos y sus variantes, revisa:

- [`ESPECIFICACION_MOVA.md`](ESPECIFICACION_MOVA.md)

---

## Licencia

Este proyecto se distribuye bajo la **Licencia MIT**. Consulta el archivo de licencia o la especificación del proyecto (`D-21` / `R1.11`) para más detalles.
