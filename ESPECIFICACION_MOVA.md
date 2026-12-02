# ESPECIFICACION_MOVA.md — v5 (Prototipo)

**Versión:** 5 — canónica. Reconstruida desde `Registro_Maestro_MOVA.md` (679 líneas, 26 secciones), integrada con las revisiones de terceros y **cerrada con las decisiones del 18-nov-2026**: licencia MIT, backend Supabase, criterios de catálogo, lista de minijuegos, control del prototipo y control de SNES/Atari.
**Sustituye a:** la v4, la v3 y la especificación original de 5 reglas + 6 flujos.
**Cambios v4 → v5:** control del prototipo **ratificado en 6 entradas**; **minijuego de plataformas withdrawal (fuera de alcance)**; reglas del tres en raya **cerradas** (3×3 clásico contra CPU básica); **600 ms** de pulsación mantenida confirmados; procedimiento **SMTP externo (Resend/Brevo)** documentado para la ronda de evaluación; **PARTE G** añadida con el parche exacto pendiente del Registro Maestro.
**Estado del MD:** el parche **FUE APLICADO el 18-nov-2026** por orden expresa del usuario («actualiza ya»). El Registro Maestro actualizado es `Registro_Maestro_MOVA.md` (751 líneas): secciones 2, 8, 9, 13.x, 14, 16, 20/21, 22.2 y 23.4 corregidas, más las nuevas **§27 (cierre de decisiones)** y **§28 (historial de cambios)**. D-27 queda cerrado.
**Destinatario:** IA que implementará MOVA (escritorio Windows).
**Trazabilidad:** cada regla conserva la referencia de sección del MD de origen (`§n`).

> **Nota de notación:** `§n` con n ≥ 1 = sección del `Registro_Maestro_MOVA.md`. `§0.x` = sección de **este** documento. `R…` = regla (Parte A). `B…` = flujo (Parte B). `C…`/`D…` = apartados de las Partes C y D. `F…` = apartados de la Parte F.

---

## 0. Cómo leer este documento

### 0.1 Estados obligatorios

| Marca | Significado | Qué hacer en la implementación |
|---|---|---|
| `[C]` | **Confirmado** por el usuario (MD, conversación del 18-nov-2026, o confirmación en revisión con otras IAs) | Implementar exactamente así. Es ley |
| `[P]` | **Propuesta** pendiente de validación experimental o de decisión posterior | Implementar de forma que el valor sea **parámetro configurable**, no constante fija |
| `[DP]` | **Decisión provisional** adoptada por ausencia de respuesta en esta ronda | Implementar así, aislada en un único punto para que revertirla sea barato |

### 0.2 Decisiones cerradas en esta ronda

| ID | Tema | Decisión | Estado |
|---|---|---|---|
| — | Interfaz de escritorio | **PySide6 (Qt 6)** | `[C]` |
| — | Inyección de entradas | **Teclado → RetroPad** con `SendInput`; ViGEm/XInput virtual como respaldo | `[C]` |
| — | Consolas | **4**: Atari 2600, NES, SNES, Sega Genesis/Mega Drive | `[C]` |
| — | Meta de juegos | **≥ 5 por consola**; si hay más, mejor; si hay menos, **se documenta la limitación** | `[C]` |
| — | Muestras | **8 muestras × 2 segundos** por botón | `[C]` |
| — | Clasificador | **KNN**, con evaluación independiente por botón | `[C]` |
| — | Nombre de los gestos | **Botón + etiqueta escrita por el jugador.** MOVA **no** define vocabulario de gestos | `[C]` |
| — | Licencia del proyecto | **Programa de código abierto completamente**; contenido del catálogo solo con licencia abierta | `[C]` |
| — | Modo sin gestos | **«Jugar sin gestos»** en el menú previo | `[C]` |
| — | Anti-falsos positivos | **3 barreras**: zona muerta + umbral de sensibilidad + filtro temporal | `[C]` |
| — | Catálogo | Se muestran **probados y aprobados** y, aparte, **los que el equipo agregue sin probar**, cada uno **marcado explícitamente** | `[C]` |
| — | **Criterios de «probado y aprobado»** | **4 criterios verificables**: licencia, arranque estable, suficiencia de entradas (≤8) y respuesta de control validada (R3.13) | `[C]` |
| — | **Licencia del proyecto** | **MIT** | `[C]` |
| — | **Backend** | **Supabase** (PostgreSQL + Auth + `supabase-py`): registro, verificación por código/correo, recuperación de contraseña, base de datos y sesión única | `[C]` |
| — | **Publicación del código** | **GitHub** | `[C]` |
| — | **Minijuegos del control de 4 direcciones** | **La culebrita**, **2048**, **Sokoban**, **Pong** y **Tres en raya** (con selección por pulsación mantenida). **Plataformas tipo Mario**: `[P]` (ver F.4) | `[C]` |
| — | **Selección por mantener** | En el tres en raya, se **mantiene la entrada A** y un **círculo de carga** en pantalla indica el progreso de la selección | `[C]` |
| — | **Botones del SNES** | ↑↓←→ + **A, B, Y, Start**. Fuera: X, Select, L, R | `[C]` |
| — | **Botones del Atari 2600** | **6 entradas**: ↑↓←→ + Fuego + Pausa/Select | `[C]` |
| — | **Control del prototipo** | **6 entradas ratificadas**: ↑↓←→ + **A (confirmar)** + **Start (pausa)** | `[C]` |
| — | **Minijuego de plataformas tipo Mario** | **FUERA DE ALCANCE** — se descarta para no complicar el prototipo | `[C]` |
| — | **Tres en raya** | Tablero **3×3 clásico**, por turnos contra **CPU básica**; gana quien **alinee 3 fichas**; cursor con ↑↓←→ y **mantener `A` 600 ms** para confirmar casilla | `[C]` |
| — | **Pulsación mantenida** | **600 ms** iniciales, **ajustables según las pruebas** | `[C]` |

### 0.3 Decisiones provisionales aún abiertas (reversibles)

| ID | Tema | Decisión provisional | Dónde está aislada |
|---|---|---|---|
| DP-01 | Botones exactos de cada control | **RESUELTO**: Atari 6, NES 8, SNES 8 (A/B/Y/Start), Genesis 8. Ver **A3.1** | `catalog/consolas.py` |
| DP-02 | Captura de la pose neutral | 2 s mirando al frente, antes de configurar el primer botón del control | `recognition/neutral.py` |
| DP-03 | Regla ante pérdida de rostro durante una muestra | La muestra se **invalida y se repite**; **no cuenta como rechazo** | `recognition/sampling.py` |
| DP-04 | Resolución y tasa de reconocimiento | **640×480 a 20 fps** (configurable 15–30) | `recognition/pipeline.py` |
| DP-08 | ~~Duración de la pulsación mantenida~~ | **RESUELTO**: **600 ms** con círculo de progreso, **ajustable según los resultados de las pruebas** (rango 300–1500) | `input/manager.py` |
| DP-05 | Ofrecer recalibración tras fallar la prueba | Se vuelve al menú del juego y se ofrece recalibrar **ese botón** o usar otra configuración | `ui/pretest/` |
| DP-07 | ~~Control del prototipo: 4 → 6 entradas~~ | **RESUELTO y ratificado**: 6 entradas (↑↓←→ + A + Start). Ver **A3.2** | `catalog/consolas.py` |
| DP-06 | Versiones de Windows | **RESUELTO**: Windows 10 64 bits (1809+) y Windows 11, 64 bits | `core/platform.py` |

### 0.4 Contradicciones internas del MD resueltas

| ID | Contradicción | **Rige** | Motivo |
|---|---|---|---|
| C-01 | §10 (1 prueba + 1 repetición + 2 intentos más con la original) **vs** §22.1 (2 intentos por botón; si falla, vuelve al menú) | **§22.1** | Posterior (15-nov). De §10 se conserva **solo** la regla anti-reinicio del contador |
| C-02 | §2 dice 3 consolas **vs** §23.4/§25.1/§26 dicen 4 | **§23.4/§25.1** | Posterior (16-nov). §2 del MD está desactualizado y debe reconciliarse |
| C-03 | §20.1 (16 juegos) **vs** §23.4 (≥5 por consola, ≈20) | **§23.4** | Posterior. Si hay menos de 5 en alguna consola, **se documenta** (§23.4) |
| C-04 | §3 (catálogo con "no verificado") **vs** §24.3 (solo probados) | **Ambos con reparto**: el catálogo muestra **probados y aprobados** + los que el equipo agregue **sin probar**, cada uno **marcado explícitamente**; en ningún caso se presenta como compatible un título no verificado | Confirmado por el usuario en esta ronda |
| C-05 | §8/§16/§20.2/§21.2 (MediaPipe y KNN son candidatos) **vs** la spec anterior que los fijaba | **KNN: `[C]` confirmado** (justificación técnica en A7.9). **MediaPipe: implementación inicial `[P]`**, aislada tras la interfaz `FaceProvider` para poder sustituirla | El análisis funcional ya está hecho (§14/§16 cumplidos); KNN además es el candidato natural para 8 muestras por clase |
| C-06 | §6 línea 88 (múltiples perfiles "no decidido") **vs** §23.1 (sí habrá) | **§23.1** | Posterior (16-nov) |
| C-07 | §16 (cambios pendientes "por definir") **vs** §24.5 (se descartan) | **§24.5** | Posterior (16-nov) |
| C-08 | §13.1 (control cuadrado de **solo 4 direcciones**) **vs** la necesidad de un gesto de pausa (§22.6) y de confirmación en el tres en raya | **6 entradas** (↑↓←→ + A + Start) | El prototipo **necesita** una entrada no direccional: sin ella no hay gesto de pausa (§22.6 exige que exista en todos los controles) ni confirmación sostenida. Ver A3.2 |

### 0.5 Corrección importante de la v2 → v3

La v2 especificaba **"KNN de 1 vecino"** como clasificador. **Eso estaba mal**: un clasificador KNN de una sola clase devuelve **una sola etiqueta por fotograma**, lo que hace **imposible** cumplir la regla de **hasta 3 acciones simultáneas** (R7.10). Un KNN con una única clase por botón solo activaría un botón a la vez.

**Corrección adoptada (A7.9, R7.13):** el reconocedor se organiza como **evaluación independiente por botón**. En cada fotograma se compara el rostro actual contra **el patrón de cada botón calibrado por separado**; **todos** los botones cuya similitud supere el umbral quedan activos en ese instante; si por ruido hubiera más de 3 activos, **se toman los 3 más fuertes** (respetando el tope de 3 y los 3 indicadores circulares).

### 0.6 Reglas inviolables (resumen ejecutivo)

1. **Offline absoluto** del núcleo: juego, reconocimiento, configuraciones y biblioteca funcionan sin Internet.
2. **MOVA emula un control estándar.** No implementa acciones por juego ("saltar", "atacar", "confirmar").
3. **8 muestras por botón, de 2 segundos cada una**; consistencia desde la 5.ª; reinicio del botón al 4.º rechazo acumulado.
4. **Máximo 3 acciones simultáneas**, obtenidas por **evaluación independiente por botón**.
5. **Ningún patrón se auto-modifica** durante la partida ni se sobrescribe sin confirmación.
6. **La prueba previa se ejecuta antes de CADA partida**, sin excepción.
7. **Pérdida de rostro → liberar entradas, NO pausar el juego.**
8. **Nunca se envía imagen ni vídeo al servidor.** Solo parámetros numéricos, y solo con consentimiento.
9. **El rostro NO es identidad biométrica** salvo el módulo opcional y consentido.
10. **La cámara no se apaga sola ni se cierra durante la partida.**
11. **Nada se borra silenciosamente**: eliminar cuenta, perfil, configuración o sesión invalidada exige confirmación o aviso explícito.
12. **MOVA no inventa nombres de gestos**: muestra el botón y la etiqueta escrita por el jugador.
13. **3 barreras anti-falsos positivos** en todo el reconocimiento (zona muerta, umbral, filtro temporal).

---

# PARTE A — REGLAS

## A1. Entorno, conectividad y hardware

- **R1.1 `[C]`** El núcleo de juego, el reconocimiento de gestos, los perfiles locales y las configuraciones funcionan **100 % sin conexión a Internet**. (§1)
- **R1.2 `[C]`** Internet se requiere **únicamente** para: registrarse, iniciar sesión, recuperar contraseña, sincronizar (opcional) y descargar juegos aprobados. (§1)
- **R1.3 `[C]`** Al **primer inicio** (y de nuevo tras reinstalar), MOVA comprueba **localmente**: sistema operativo, CPU/arquitectura, RAM y disponibilidad/compatibilidad de la cámara. **No se envía ningún dato de hardware al servidor.** (§23.3)
- **R1.4 `[C]`** Si el equipo no cumple los **requisitos mínimos generales**: aviso explicativo y **cierre**. No hay modo limitado para ese caso. (§23.3)
- **R1.5 `[C]`** Si cumple los generales pero no los del **módulo opcional de identidad facial**: ese módulo se **deshabilita** y el resto de MOVA sigue plenamente operativo. (§23.2, §23.3)
- **R1.6 `[C]`** Los requisitos generales se procurarán accesibles, pero **no se garantiza compatibilidad con cualquier computador**. (§23.3)
- **R1.7 `[C]`** La verificación puede **habilitar o deshabilitar funciones**; no se transmite esa información a la cuenta. (§23.3)
- **R1.8 `[DP]`** La comprobación se reejecuta tras **reinstalar la aplicación** (§23.3); el punto exacto de re-disparo es `[P]`.
- **R1.9 `[C]`** Aplicación de **escritorio para Windows**, escrita en **Python**, con la restricción de ser **fluida, de respuesta rápida y de mínimo consumo**, sin privar al propio programa de los recursos que necesita. (18-nov)
- **R1.10 `[DP]`** **Solo Windows**, 64 bits: Windows 10 (1809 o superior) y Windows 11. La comprobación de R1.3 lo verifica. (Plataforma de referencia en C2)
- **R1.11 `[C]`** **El proyecto es de código abierto completamente.** Consecuencia obligatoria: **toda dependencia y todo el contenido del catálogo** deben ser de **licencia abierta**, y el propio MOVA se publica bajo licencia abierta. (18-nov)
- **R1.12 `[C]`** El reconocimiento de gestos debe funcionar **apenas se instala y descarga**, sin depender de Internet ni de un servicio remoto. Todo lo que exija conexión (cuenta, guías online, sincronización, recomendaciones) es **etapa posterior o adicional**, nunca un prerrequisito del núcleo. (18-nov)

## A2. Cuentas, perfiles y sesiones

- **R2.1 `[C]`** Registro: **nombre completo, nombre de usuario, fecha de nacimiento, correo, contraseña y confirmación**. (§4.1)
- **R2.2 `[C]`** La **fecha de nacimiento es obligatoria**; MOVA calcula la edad. **Solo 18 años o más**; si es menor, **el registro no se completa**. (§4.1)
- **R2.3 `[C]`** **Género opcional**: «Masculino», «Femenino», «Otro». (§4.1)
- **R2.4 `[C]`** **Verificación por código al correo antes del primer inicio de sesión.** Código incorrecto o vencido **no completa la verificación**. (§4.1)
- **R2.5 `[C]`** Tras registro + verificación, **sesión automática** y salto directo a la pantalla principal de consolas, **sin volver a pedir credenciales**. (§4.1)
- **R2.6 `[C]`** Recuperación de contraseña desde «¿Olvidaste tu contraseña?»: se envía un **enlace al correo registrado** con **vigencia limitada**; el usuario establece y **confirma** una nueva. (§4.1)
- **R2.7 `[C]`** Sin sesión activa: pantalla **Registrarse / Iniciar sesión / Recuperar contraseña**. Ambas acciones principales **requieren Internet**. (§4)
- **R2.8 `[C]`** Tras iniciar sesión se puede seguir usando **todo lo local sin conexión**. Si cierra sesión, hace falta Internet para volver a entrar. (§4)
- **R2.9 `[C]`** Una cuenta puede tener **varios perfiles de jugador independientes**. (§23.1 — resuelve C-06)
- **R2.10 `[C]`** **Una sola sesión activa por cuenta y dispositivo**. (§4, §23.1)
- **R2.11 `[C]`** Iniciar sesión en **otro dispositivo con conexión invalida la sesión anterior**; el equipo anterior **muestra el aviso** al recuperar conexión. (§4)
- **R2.12 `[C]`** Un dispositivo desconectado **puede seguir operando localmente** hasta recuperar Internet y comprobar que su sesión ya no está autorizada. (§4)
- **R2.13 `[C]`** Una sesión invalidada que recupera conexión **no envía** sus datos ni cambios pendientes; **debe cerrarse/bloquearse**. (§4, §24.5)
- **R2.14 `[C]`** **No se mezcla** la cola pendiente de una sesión invalidada con una sesión nueva. (§4)
- **R2.15 `[C]`** Los cambios locales sin conexión **no sobrescriben silenciosamente** cambios válidos de otro dispositivo. (§4, §12)
- **R2.16 `[C]`** **Los cambios locales se guardan antes de intentar sincronizarlos.** (§12)
- **R2.17 `[C]`** **Las configuraciones ya guardadas no se borran** por cerrar sesión o por invalidarse la sesión. Los cambios **pendientes** de esa sesión sí se descartan para sincronización. (§12, §24.5)
- **R2.18 `[C]`** **Varias cuentas pueden usar el mismo computador**, con datos, preferencias y favoritos **separados**. (§4)
- **R2.19 `[C]`** Los perfiles normales **pueden sincronizarse** por servidor. **Sincronizar perfiles no implica sincronizar referencias biométricas.** (§23.1, §24.1)
- **R2.20 `[C]`** La pantalla principal muestra el **perfil activo: nombre, foto y opción de cerrar sesión**. (§4.1)
- **R2.21 `[C]`** Tras un inicio de sesión exitoso se muestra **«¡Bienvenido, [nombre de usuario]!»**; **desaparece a los 4 segundos** y a continuación se muestra la pantalla principal. (§4.1)
- **R2.22 `[C]`** Eliminar una cuenta elimina de una vez la cuenta, sus perfiles, sus configuraciones sincronizadas y los demás datos asociados **en el servidor**, con **confirmación explícita y clara** previa. (§24.2)
- **R2.23 `[C]`** Eliminar un perfil elimina también sus configuraciones generales y específicas, con **confirmación previa**. (§24.2)
- **R2.24 `[C]`** La eliminación de copias locales en **otros dispositivos** debe contemplarse: si están desconectados, al reconectarse **aplican la eliminación pendiente o invalidan los datos** asociados. (§24.2)
- **R2.25 `[P]`** Mecanismo de **versiones y detección de conflictos** entre dispositivos: se diseña más adelante; **nunca sobrescritura silenciosa** ni duplicados. (§12, §16)
- **R2.26 `[C]`** **Backend: Supabase** (PostgreSQL + Auth + cliente oficial `supabase-py`). Cubre de fábrica: registro con correo, **envío automático del código/enlace de verificación** (R2.4), **recuperación de contraseña** (R2.6), y base de datos relacional para cuentas, perfiles, configuraciones, favoritos y estado de sesión. **No se requiere servidor propio.**
- **R2.27 `[C]`** **La sesión única NO es nativa de Supabase Auth**: se implementa con una tabla `active_sessions` (`user_id`, `device_id`, `token_hash`, `updated_at`) verificada en **cada operación que toque el servidor** (sincronización, catálogo remoto, favoritos). Un inicio de sesión en otro dispositivo **inserta la fila nueva e invalida la anterior** → el equipo anterior lo detecta **al reconectar** y muestra el aviso (R2.11, R2.13).
- **R2.28 `[C]`** **RLS (Row Level Security)** por `user_id`: ninguna cuenta puede leer ni escribir datos de otra. Esto implementa R2.18 y R4.21 en el lado del servidor, no solo en el cliente.
- **R2.29 `[C]`** **Los archivos de juego NO se almacenan en Supabase Storage**: se descargan de la ubicación administrada por el proyecto (carpeta/Drive o repositorios autorizados). El backend solo guarda **metadatos y rutas** (R3.10, R14.5).
- **R2.30 `[C]`** **Límites del plan gratuito de Supabase** (tasa de envío de correo, conexiones, almacenamiento):
  - **Para desarrollo individual** (programar y probar en solitario hoy), **el SMTP por defecto de Supabase basta**: no hay que configurar nada.
  - **Para la ronda de evaluación con los participantes** (varios registros con correo con código en poco tiempo), el límite de envío por hora **sí puede quedarse corto**. Procedimiento: en el panel de Supabase, **Settings → Auth → SMTP**, configurar una **clave gratuita de Resend o Brevo** (~5 minutos de configuración) → desaparece el límite de correos por hora.
  - El cambio es **localizado**: toda la comunicación con el backend pasa por `supabase-py`, así que el proveedor de correo no toca el resto del código.
- **R2.31 `[P]`** R13.10 («bases de datos relacionales distribuidas»): Supabase ancla la **parte transaccional** (cuentas, configuraciones, favoritos); el **servicio de recomendaciones** puede apoyarse en su propia capa analítica. La redacción de esta conciliación queda pendiente.

## A3. Consolas, controles y catálogo

- **R3.1 `[C]`** Consolas objetivo (**4**): **Atari 2600, NES, SNES y Sega Genesis / Mega Drive**. (§23.4, §25.1 — resuelve C-02)
- **R3.2 `[C]`** Máximo **8 entradas lógicas configurables por control**, contando las direcciones si se representan como acciones independientes. (§2)
- **R3.3 `[C]`** **No** se incluyen variantes con más entradas. Incorporar otras consolas, variantes o más entradas **queda fuera del alcance inicial** y no debe presentarse como requisito. (§2)
- **R3.4 `[C]`** El alcance se limita a **juegos seleccionados que funcionen con esos controles de referencia**. Si un juego exige entradas no representables, **se marca como incompatible**; no se promete compatibilidad universal. (§2)

### A3.1 Botones de referencia por consola `[DP]`

> **Requisito que se cumple en todos los casos:** el control debe incluir **una entrada de pausa/despausa**, porque §22.6 exige que "el gesto asignado para despausar" **esté presente en todos los controles**.

| Consola | Entradas lógicas (≤ 8) | Estado | Nota |
|---|---|---|---|
| **Atari 2600** | Arriba, Abajo, Izquierda, Derecha, **Fuego**, **Pausa/Select** | `[C]` | **6 entradas.** El mando real solo tiene cruceta + 1 botón; **Start no existe** en el Atari, por eso la pausa es una entrada lógica añadida |
| **NES** | Arriba, Abajo, Izquierda, Derecha, A, B, **Start**, **Select** | `[C]` | 8 exactas. `Start` sirve para pausar/despausar |
| **SNES** | Arriba, Abajo, Izquierda, Derecha, A, B, **Y**, **Start** | `[C]` | 8 de 12 físicas. **X, Select, L y R quedan fuera** del alcance inicial; los títulos que los exijan se marcan **Incompatible** |
| **Sega Genesis** | Arriba, Abajo, Izquierda, Derecha, A, B, C, **Start** | `[C]` | 8 exactas del mando clásico. `Start` sirve para pausar/despausar |
| **Control cuadrado (prototipo)** | Arriba, Abajo, Izquierda, Derecha, **A**, **Start** | `[C]` | **6 entradas ratificadas.** Ver A3.2 |

**Sobre «¿Y o X?» (SNES).** El mando del SNES tiene **12 entradas físicas**: cruceta (4), botones frontales **X, Y, A, B** (4), gatillos **L y R** (2), **Start** y **Select** (2). Como MOVA admite **máximo 8**, hay que descartar 4.
- **Se conservan A y B porque son imprescindibles**: en los juegos de plataformas SNES, **A** es la acción y **B** es correr/saltar (en *Super Mario World*, exactamente eso).
- **Entre X e Y se elige Y.** Ambos son "botones altos" (X arriba-izquierda, Y arriba-derecha). La razón práctica: la mayoría del homebrew de SNES con licencia abierta usa **A, B y Start**, y el tercer botón de cara casi nunca es imprescindible. **La diferencia real la decide el catálogo**: si un título exige **X**, se marca **Incompatible** (R3.13, criterio 3). Por eso la elección es `Y` y no `X` sin dejar de ser correcta.
- **Quedan fuera**: X, Select, L, R.

**Justificación del límite de 8 (no subir a 12):**
1. Regla ya confirmada del proyecto (§2): máximo 8 entradas lógicas por control.
2. **Fatiga y calibración real**: 8 muestras × 2 s = **16 s como mínimo por botón**; con 8 botones, un control completo son **≈ 2 minutos de calibración**; con 12 botones serían ≈ 4 minutos y exigirían 12 gestos voluntarios bien diferenciados, con alta tasa de falsos positivos.
3. **Compatibilidad**: los títulos de licencia abierta que se/usarán se juegan con esas 8 entradas. Los que exigen `L`, `R`, `X` o `Select` se marcan **Incompatible** (§2, §23.4).

**Pendiente de ratificación del usuario:** la lista exacta del SNES (y si Atari se queda en 5 o 6 entradas).

- **R3.5 `[C]`** El programa mantiene un **catálogo integrado** de juegos por consola, sobre una **base de datos del catálogo administrada por el equipo**. (§3)
- **R3.6 `[C]`** La pantalla principal muestra las consolas. Al pasar el cursor sobre el control o pulsar el botón correspondiente aparece una **ventana emergente con la distribución del control**. (§3)
- **R3.7 `[C]`** Al pulsar el nombre de una consola se abre una **ventana emergente informativa que solo muestra los juegos disponibles**; **desde ahí no se inicia ningún juego**. (§3)
- **R3.8 `[C]`** Esa ventana informativa es **distinta** de la pantalla posterior de selección y ejecución. (§3)
- **R3.9 `[C]`** En la lista informativa se muestran **primero los juegos probados y aprobados**, identificados claramente como **verificados**. (§3)
- **R3.10 `[C]`** Los demás juegos tienen **enlace de descarga** a una ubicación administrada por el proyecto o a páginas oficiales/repositorios autorizados. **El programa no almacenará todos los instaladores dentro de la instalación.** (§3)
- **R3.11 `[C]`** El catálogo **muestra dos grupos**:
  - **Probados y aprobados**: verificados por el equipo (compatibilidad confirmada + licencia abierta).
  - **Sin probar**: agregados por el equipo, **con licencia abierta verificada y con funcionamiento comprobado al menos una vez**, pero **sin la batería completa de pruebas**. **Se marcan de forma explícita y visible como "sin probar".**
  - En **ningún** caso se presenta como compatible un título no verificado. (§3, §24.3, C-04)
- **R3.12 `[C]`** Estados del catálogo: **Probado y aprobado**, **No verificado**, **Incompatible**. Distinguen validación positiva, falta de pruebas e incompatibilidad comprobada. **"No verificado" no equivale a "Incompatible"**. (§3, §20)
- **R3.13 `[C]`** **Criterios de «Probado y aprobado» — 4 criterios verificables.** Un juego entra al catálogo con esa etiqueta solo si cumple **los cuatro**:
  1. **Licencia verificada**: es homebrew, freeware, de dominio público o cuenta con **permiso explícito de distribución**. (§23.4, R1.11)
  2. **Arranque estable**: abre y corre **fluido en el núcleo del emulador seleccionado**, **sin errores gráficos ni de audio bloqueantes**. (§25.2)
  3. **Suficiencia de entradas (≤ 8)**: se puede **jugar y superar al menos el primer nivel o la primera pantalla completa** usando **únicamente** las entradas del control de referencia — sin requerir botones excluidos como **L, R o X** en SNES. (§2, A3.1)
  4. **Respuesta de control validada**: responde correctamente **tanto en los menús del juego como en partida**, a **pulsaciones cortas, mantenidas y combinaciones simultáneas** realizadas mediante los **gestos calibrados**. (§25.2, R7.16)
- **R3.13b `[C]`** Si un juego cumple 1–3 pero no el 4, entra como **«sin probar»** (R3.11). Si no cumple 2 o 3, se marca **Incompatible**. **Registro mínimo por entrada**: emulador/núcleo, juego, entradas requeridas, configuración usada, resultado de la prueba y licencia.
- **R3.14 `[C]`** Meta: **≥ 5 juegos por consola**; **si hay más, mejor**; **si no se llega a 5 en alguna consola, se documenta la limitación** y **no se suple con contenido sin autorización**. (§23.4, 18-nov)
- **R3.15 `[C]`** Solo contenido con **licencia abierta** (homebrew, freeware, dominio público o permiso explícito). **No se incluyen ROMs comerciales ni archivos de BIOS** sin derechos. (§23.4, R1.11)
- **R3.16 `[C]`** El usuario puede **marcar favoritos** y la lista tiene **buscador por nombre**. (§3)
- **R3.17 `[C]`** La compatibilidad del catálogo se basa en **juegos seleccionados y verificados**, no en una promesa universal. (§14, §20)
- **R3.18 `[C]`** Respetar derechos, licencias y condiciones de las fuentes. La **compatibilidad técnica** y la **autorización legal** son cosas distintas. (§3, §20.2)

### A3.2 Control cuadrado del prototipo: 6 entradas `[C]`

**Ratificado por el usuario el 18-nov-2026.** Este es el **único punto de la especificación que se aparta del Registro Maestro** (§13.1 dice «control cuadrado simple con solo cuatro direcciones»); el parche correspondiente está preparado en la **PARTE G** y se aplica solo con la orden expresa del usuario.

**Por qué el cambio es necesario.** §22.6 exige que **el gesto de despausar esté presente en todos los controles**, y el control cuadrado, tal como está en §13.1, **solo tiene 4 direcciones**: no tiene ninguna entrada que pueda servir de pausa. Además, el tres en raya con selección por pulsación mantenida necesita una **entrada de confirmación** que no sea una dirección. Son dos necesidades que apuntan al mismo sitio.

**Configuración propuesta (6 entradas):**

| Entrada | Función en los minijuegos |
|---|---|
| ↑ ↓ ← → | Navegación / movimiento |
| **A** | **Confirmar** (en el tres en raya: mantener para llenar el círculo de carga) / saltar o disparar en el juego de plataformas |
| **Start** | **Pausa / reanudar** — cumple R10.17 en este control |

**Consecuencias (cuantificadas):**
- **Calibración**: 6 botones × 16 s ≈ **96 s mínimo**, es decir **algo más de 2 minutos** por control (con 4 serían ≈ 64 s). Aceptable para el prototipo.
- **Riesgo de falsos positivos**: 6 gestos distintos en lugar de 4 → **más riesgo de confusión entre gestos**, mitigado por las 3 barreras de A7.16 y por exigir que `A` y `Start` sean gestos **visiblemente distintos** de las direcciones.
- **Cumplimiento del MD**: **no viola** §2 (máximo 8 entradas lógicas); sí **se aparta de la descripción literal de §13.1** («control cuadrado simple con solo cuatro direcciones») → parche preparado en **PARTE G**, pendiente de orden (D-27).
- **Alcance final**: el control de 6 entradas queda justificado por **dos** necesidades (gesto de pausa + confirmación mantenida del tres en raya). El minijuego de plataformas **queda fuera de alcance**, por lo que **no** es un requisito para esta decisión.
- **No es una quinta consola**: sigue siendo la opción de prototipo, con su propia lista de minijuegos.

**Alternativa de 5 entradas** (↑↓←→ + una sola acción): `A` haría de confirmar **y** de pausa. Se descarta porque una misma entrada con dos significados (mantener vs. pulsar) hace ambigua la selección del tres en raya y la pausa del juego. **Se recomienda 6.**

## A4. Configuraciones: ciclo de vida completo

- **R4.1 `[C]`** Una configuración **pertenece a una consola/tipo de control** y tiene un **nombre personalizado elegido por el jugador**. (§6)
- **R4.2 `[C]`** **Todas** las configuraciones —generales, específicas, reutilizadas y guardadas desde sesiones temporales— **deben poder identificarse por su nombre**. (§6)
- **R4.3 `[C]`** **El nombre es obligatorio**: no se puede guardar una configuración sin nombre. (§6)
- **R4.4 `[C]`** El nombre es **único dentro de la misma consola/control**; no se permiten duplicados. Aplica también al **renombrado**. (§6)
- **R4.5 `[C]`** Una configuración puede asociarse con **varios juegos** de esa consola. Un juego puede tener **varias** configuraciones. (§6)
- **R4.6 `[C]`** Las **configuraciones generales** sirven de **base** para crear otras, **sin modificar la original**. (§6)
- **R4.7 `[C]`** Al entrar a un juego ya utilizado se muestra **primero la última configuración utilizada** para ese juego. (§6)
- **R4.8 `[C]`** Al seleccionar otro juego de la misma consola, puede escoger entre configuraciones ya creadas **o crear una nueva**. (§6)
- **R4.9 `[C]`** Al preparar una configuración para un juego: (a) configuración general, (b) reutilizar una existente asociada a otro juego, (c) editar una existente, (d) crear una nueva desde cero. (§6)
- **R4.10 `[C]`** Al **editar una configuración asociada**, MOVA **pregunta** si los cambios aplican **solo al juego actual** (creando una configuración independiente) **o a todos los juegos vinculados**. Con "solo este juego", **la original y los demás juegos quedan sin cambios**. (§6)
- **R4.11 `[C]`** **Antes de modificar una configuración asociada a juegos, MOVA indica qué juegos la utilizan.** (§6)
- **R4.12 `[C]`** El usuario puede **renombrar** una configuración, manteniendo la unicidad. (§6)
- **R4.13 `[C]`** El usuario puede **eliminar** configuraciones. **Antes de eliminar** una configuración asociada a juegos, MOVA **muestra una advertencia**. (§6)
- **R4.14 `[C]`** Si se elimina una configuración vinculada, **esos juegos quedan sin ella**; al intentar iniciarlos, **MOVA pide seleccionar o crear otra**. (§6)
- **R4.15 `[C]`** **No existe acción separada de "duplicar"**: la variante se crea editando y decidiendo el alcance. (§6, §7)
- **R4.16 `[C]`** **No** se muestra fecha de creación ni de última modificación. (§6)
- **R4.17 `[C]`** El usuario puede **cambiar la configuración vinculada a un juego desde su menú**, **sin repetir** el proceso de configuración. (§6)
- **R4.18 `[C]`** La lista de configuraciones tiene **buscador**. (§6)
- **R4.19 `[C]`** **Alcance por etapas**: etapa 1 = configuración general + configuración nueva para un juego + configuración temporal de una sesión; etapa 2 = reutilización entre juegos y edición con gestión de asociación. **El diseño debe soportarlas desde el inicio.** (§6)
- **R4.20 `[C]`** Los **archivos de juego se comparten localmente** entre cuentas del mismo computador. Si una cuenta quita un juego, **se elimina primero el vínculo**; **solo se desinstala cuando ninguna cuenta lo tiene vinculado**. (§5)
- **R4.21 `[C]`** Configuraciones y datos de las cuentas **se mantienen separados** aunque compartan los mismos archivos. (§5)
- **R4.22 `[C]`** **Recalibración individual por botón**: el almacenamiento de una configuración es un **diccionario por entrada** (p. ej. `"A": [8 vectores]`, `"B": [8 vectores]`, `"Start": [8 vectores]`). Al recalibrar un solo botón, **solo se sobrescribe esa clave**, el resto del archivo **no se toca** y el clasificador **se recarga** con ese cambio, **sin recalibrar nada más**. (§6 + revisión técnica)

## A5. Configuraciones temporales

- **R5.1 `[C]`** El jugador puede usar una **configuración temporal** para una sola sesión de juego. (§7)
- **R5.2 `[C]`** Al terminar la sesión o cerrar el juego, se pregunta si desea **guardarla para el juego actual**, **asociarla a varios juegos seleccionados** o **reemplazar la configuración general** (con **confirmación explícita**). (§7)
- **R5.3 `[C]`** Si decide **no guardarla**, **se elimina**. (§7)
- **R5.4 `[C]`** **Crear una configuración nueva o recalibrar no sobrescribe existentes sin preguntar.** (§7)
- **R5.5 `[C]`** Una temporal que se guarda **debe recibir nombre** (obligatorio y único en la consola). (§6 + §7)

## A6. Captura facial, normalización y reconocimiento

- **R6.1 `[C]`** La **cámara es la entrada de vídeo principal**. (§8)
- **R6.2 `[P]`** Se utiliza **MediaPipe Face Landmarker (modelo lite)** como implementación inicial, aislada tras la interfaz `FaceProvider` para poder sustituir la variante sin tocar el resto. La variante concreta **sigue sujeta a validación técnica**. (§8, §21.2, C-05)
- **R6.3 `[C]`** El sistema **no puede depender de distancias absolutas en píxeles**: la cara del jugador **nunca estará en la misma parte de la pantalla ni a la misma distancia** — puede estar más alejada, más cerca, a la derecha, a la izquierda o centrada. (18-nov)
- **R6.4 `[C]`** Se usan **características normalizadas, relaciones geométricas y cambios respecto a una posición neutral**, gestionando **desplazamiento y rotación** del rostro cuando sea viable. (§8)
- **R6.5 `[C]`** **La normalización geométrica es la que aporta la invariancia** a posición, distancia y escala; el clasificador **opera sobre esas proporciones ya normalizadas**, no sobre píxeles. Por eso el comportamiento del sistema no depende de dónde esté el jugador en el encuadre. (18-nov, y es la razón técnica del uso de KNN)
- **R6.6 `[C]`** **La normalización geométrica no garantiza** por sí sola que dos personas tengan patrones idénticos ni que el sistema identifique a una persona. (§8)
- **R6.7 `[C]`** Antes de iniciar una partida, el usuario debe poder **comprobar que su rostro neutral es compatible** con la referencia de la configuración. Es **comprobación de compatibilidad del modelo**, **no reconocimiento biométrico de identidad**. (§8)
- **R6.8 `[C]`** **La validación de gestos y la referencia neutral se diferencian conceptualmente**: un fallo puede indicar que la referencia no coincide **o** que los gestos no se reconocen. Deben poder **reportarse por separado**. (§8)
- **R6.9 `[C]`** Si la referencia deja de ser compatible, **no se reemplazan automáticamente** las configuraciones: **se pregunta al jugador** (recalibrar nueva conservando la anterior / usar otra / cancelar). (§8)
- **R6.10 `[C]`** **No está confirmado que se implemente reconocimiento biométrico de identidad** y **no debe presentarse como requisito aprobado** (salvo el módulo opcional de A12). (§8)
- **R6.11 `[C]`** Documentar **iluminación, posición de cámara y oclusiones** como **condiciones de validez** y fuentes de error. (§20)
- **R6.12 `[C]`** **Reconocimiento de gestos voluntarios ≠ clasificación de expresiones emocionales.** (§20)
- **R6.13 `[C]`** La **sensibilidad es un ajuste general por configuración**, no por gesto. (§25.3)
- **R6.14 `[P]`** Validar experimentalmente la tolerancia a distancia, orientación y cambios de apariencia facial. (§16)
- **R6.15 `[C]`** **No se usa el rostro como identificación biométrica** para la comprobación previa: se comprueba la **compatibilidad funcional del gesto**, no la identidad. (§20)

## A7. Muestreo, clasificación y validación de cada gesto

- **R7.1 `[C]`** **Cada botón/entrada lógica se configura por separado.** (§9)
- **R7.2 `[C]`** Se recogen **8 muestras por botón**. (§9)
- **R7.3 `[C]`** **Cada muestra dura 2 segundos.** (18-nov)
- **R7.4 `[C]`** **Qué es una muestra:** una **ventana temporal de 2 segundos** que se **resume en un único vector de características** (p. ej. la **mediana** de los vectores de los fotogramas válidos de esa ventana). **No** se guarda la señal cruda de 2 s, sino el vector resumen. (Revisión técnica)
- **R7.5 `[C]`** **Antes de cada muestra** MOVA muestra un **aviso o cuenta regresiva** para que el jugador se prepare. (Revisión técnica)
- **R7.6 `[DP]`** Si **se pierde el rostro durante los 2 s** de una muestra, la muestra **se invalida y se vuelve a pedir esa misma muestra**; **no cuenta como muestra rechazada**. (Revisión técnica — DP-03)
- **R7.7 `[C]`** **Desde la quinta muestra** se empieza a evaluar la consistencia del conjunto. (§9)
- **R7.8 `[C]`** Si una muestra es **muy diferente del patrón**, **se rechaza** y **se solicita repetirla**. (§9)
- **R7.9 `[C]`** Si se acumulan **4 muestras rechazadas** para ese botón, **aunque no sean consecutivas**, **se reinicia inmediatamente la captura de ese botón** desde cero. (§9)
- **R7.10 `[C]`** Si las muestras son demasiado distintas y **no se identifica un patrón consistente**, se **pide empezar de nuevo** con ese botón. (§9)
- **R7.11 `[P]`** Los **umbrales** y la definición de "muestra muy diferente" **quedan por validar experimentalmente**: deben ser **parámetros configurables**, nunca constantes fijas. (§9, §16)
- **R7.12 `[C]`** El sistema coordina **hasta tres acciones simultáneas** si el juego lo requiere. (§9)
- **R7.13 `[C]`** **Arquitectura del reconocedor — evaluación independiente por botón** (corrección crítica, ver §0.5):
  1. En cada fotograma se extrae el vector de rasgos normalizado del rostro actual.
  2. Se **compara por separado contra el patrón de CADA botón calibrado** (distancia/KNN 1-vecino por botón, en su propio subespacio).
  3. **Todos** los botones cuya similitud supere el umbral de sensibilidad general quedan **activos en ese instante**.
  4. Si por ruido hubiera **más de 3 activos**, se **toman los 3 más fuertes** (se respeta el tope de 3 acciones simultáneas y los 3 indicadores circulares).
  5. **Un clasificador de clase única NO se usa**, porque devolvería una sola etiqueta por fotograma e impediría las 3 acciones simultáneas. (§7, §9)
- **R7.14 `[C]`** **No hay combos predefinidos**: solo **combinaciones de entradas independientes**, hasta el máximo (3). (§9)
- **R7.15 `[C]`** Medir **activaciones falsas** y **fatiga**; poder ajustar **umbral** y **tiempo de activación**. (§20)

- **R7.16 `[C]`** **Mantener una entrada mientras el gesto se reconoce es parte de la emulación normal en la v1**, no un modo opcional: la entrada está pulsada mientras dura el gesto y se libera al soltarlo. Lo que queda pendiente (R9.6, D-12) son los modos **especiales** de *pulsación única* y *repetición automática*. Esto es lo que permite validar el **criterio 4** del catálogo (pulsaciones mantenidas) en la primera versión. (Cierra la aparente tensión entre R9.6 y R3.13)
- **R7.17 `[C]`** El gestor de entradas **expone, para cada entrada activa, su duración de pulsación acumulada** (milisegundos). Eso permite que un minijuego implemente **selección por mantener** (p. ej. el círculo de carga del tres en raya) **sin tocar la capa de reconocimiento** ni el reconocedor de gestos.

### A7.16 Anti-falsos positivos: las 3 barreras `[C]`

> El objetivo es que un parpadeo, un trago o un movimiento de la boca al hablar **no** dispare botones. Son tres barreras **independientes y acumulativas**, todas presentes en cada fotograma.

| Barrera | Regla | Efecto |
|---|---|---|
| **1. Zona muerta (deadzone) respecto a la pose neutral** | Si el rostro está **cerca de la referencia neutral capturada**, el sistema **ignora cualquier movimiento pequeño** antes siquiera de comparar con los botones | Una expresión de reposo no dispara nada |
| **2. Umbral de similitud = sensibilidad general de la configuración** | Cada botón calibrado **solo se activa** si el gesto actual alcanza un **porcentaje mínimo de parecido** con sus 8 muestras. **Ajustable desde la sensibilidad general** (no por botón, R6.13) | Ruido facial o expresión leve no supera el umbral |
| **3. Filtro temporal (debounce)** | El gesto debe **mantenerse detectado al menos 2–3 fotogramas seguidos** (~100–150 ms a 20 fps) para presionar el botón | Un parpadeo rápido no alcanza a presionar |

**Interacción con R7.13:** la barrera 2 se aplica **por botón** (cada botón tiene su propio umbral efectivo, derivado del general), y la barrera 3 se aplica **al conjunto de activaciones** de ese fotograma.

## A8. Prueba previa al juego y fallos de configuración

- **R8.1 `[C]`** La prueba se ejecuta **antes de CADA inicio de juego**, aunque ya se haya aprobado en la misma sesión. Si se sale del juego y se vuelve a entrar, **se repite**. (§22.1)
- **R8.2 `[C]`** Antes de iniciar, se comprueba que la **referencia neutral sea suficientemente compatible** y se **solicita una prueba de los controles configurados**. (§10)
- **R8.3 `[C]`** La prueba pide los gestos de los botones de la configuración, **uno por uno**. El botón evaluado y su **etiqueta** aparecen en la **parte superior izquierda**. (§22.1, §22.4)
- **R8.4 `[C]`** **Dos intentos como máximo** por botón durante esa prueba. (§22.1)
- **R8.5 `[C]`** Si el gesto no se reconoce en esos intentos, **la prueba termina** y la aplicación **vuelve al menú del juego**, donde la configuración asociada **sigue visible** junto con el botón de iniciar. (§22.1)
- **R8.6 `[C]`** **Cerrar y reabrir la pantalla de prueba NO reinicia el contador** de intentos. (§10, conservado pese a C-01)
- **R8.7 `[C]`** **No hay pantalla de resumen final**: completar el recorrido de todos los botones **aprueba** la prueba. (§22.1)
- **R8.8 `[C]`** La prueba **no demuestra identidad biométrica**: comprueba que los gestos configurados se reconocen. (§10, §20)
- **R8.9 `[C]`** Al reconocer correctamente el gesto, el botón **se ilumina en verde** y aparece brevemente **«¡Reconocido!»** antes de continuar. (§22.3)
- **R8.10 `[DP]`** Al fallar un botón tras los 2 intentos, además de volver al menú del juego, MOVA ofrece un **aviso amiglio** del tipo: *«No se pudo reconocer el gesto para [Botón]. ¿Deseas recalibrar este botón o probar con otra configuración?»* → **recalibrar solo ese botón** (R4.22) **o elegir otra configuración**. (DP-05)

## A9. Emulación de entradas y arquitectura por capas

- **R9.1 `[C]`** Para las 4 consolas, el comportamiento base es **emular las entradas de un control estándar**. MOVA reconoce los gestos y **envía las entradas al emulador**; el juego las interpreta según su lógica original. (§25.1)
- **R9.2 `[C]`** **MOVA NO implementa acciones específicas de cada juego** ("saltar", "atacar", "confirmar"). Una misma entrada puede significar cosas distintas según el juego y el contexto. (§25.1)
- **R9.3 `[C]`** El mapeo corresponde a las **entradas del control virtual** y a la configuración del emulador/juego. **No se exige conocer el significado semántico** de cada botón dentro de cada título. (§25.1)
- **R9.4 `[C]`** **Al cerrar el juego o al perder el rostro, se liberan todas las entradas.** (§25.4)
- **R9.5 `[C]`** El prototipo **debe validar** (criterio de aceptación):
  1. **Correspondencia de botones.**
  2. **Presionar y liberar** ambos estados, **sin botones atascados**.
  3. **Navegación de menús** del emulador **y** del juego; cualquier diferencia se documenta.
  4. **Compatibilidad con el emulador** en cada plataforma. (§25.2)
- **R9.6 `[C]`** Primera versión: **emulación normal** de entradas; **no** son obligatorios los modos de pulsación única, repetición o mantenida; se deciden por pruebas. (§25.3)
- **R9.7 `[C]`** Un ajuste particular para un juego se documenta como **adaptación específica**, **nunca como lógica general** de MOVA. (§25.5)
- **R9.8 `[C]`** Los minijuegos propios o los juegos de código abierto incorporados **pueden requerir lógica o integración específica** según sus necesidades. (§25.5)
- **R9.9 `[C]`** **Separación obligatoria de capas**: captura → reconocimiento → interpretación de acciones → adaptador de entradas → ejecución del juego. (§20)
- **R9.10 `[C]`** Distinguir **gestos voluntarios** de **expresiones emocionales**. (§20)
- **R9.11 `[C]`** Desde el diseño inicial: **entradas sostenidas, liberación de botones y combinaciones simultáneas**. (§20)
- **R9.12 `[C]`** El mecanismo de envío de entradas debe ser **SendInput / scancodes**, **no** `pyautogui` ni atajos de clic, porque en Windows las librerías de envío simplificadas suelen fallar con RetroArch. La **decisión final del mecanismo se toma tras la prueba de concepto**, no antes. (Revisión técnica)

## A10. Ventana de cámara e indicadores

- **R10.1 `[C]`** Durante la prueba previa y mientras se juega, se muestra un **cuadro pequeño con la imagen de la cámara** que permita distinguir claramente el rostro. (§22.3)
- **R10.2 `[C]`** Va en la **parte superior izquierda** y se diferencia claramente de la imagen del juego. (§22.3)
- **R10.3 `[C]`** **Tamaño fijo**, **no redimensionable**. (§22.5)
- **R10.4 `[C]`** El jugador **sí puede moverla** si tapa algo importante. (§22.5)
- **R10.5 `[C]`** La **misma ventana** está en la prueba previa (juego aún sin iniciar) **y durante la partida**. (§22.5)
- **R10.6 `[C]`** **Borde pequeño y discreto.** (§22.6)
- **R10.7 `[C]`** **No puede cerrarse ni minimizarse manualmente** durante el juego. (§22.6)
- **R10.8 `[C]`** **Siempre por encima** de la ventana del juego, **también en los menús propios del juego**. (§22.6)
- **R10.9 `[C]`** **Sin textos de estado**: solo la imagen del rostro y los indicadores de botones activos. (§22.6)
- **R10.10 `[C]`** Permanece visible durante todo el juego y **se cierra junto con él**. (§22.6)
- **R10.11 `[C]`** Si el jugador se aleja o deja de mostrar el rostro, el juego **NO se pausa automáticamente**. (§22.6, §25.4)
- **R10.12 `[C]`** La posición movida **no se conserva** para partidas futuras: cada partida nueva vuelve a la **posición inicial predeterminada**. (§22.6)
- **R10.13 `[C]`** Indicadores **minimalistas y circulares**, con el símbolo o nombre correspondiente (p. ej. flecha para «Subir»). **Sin apariencia de botones físicos ni fondo adicional.** (§22.6)
- **R10.14 `[C]`** Aparecen **solo mientras se reconozca el gesto** y **desaparecen inmediatamente** si deja de detectarse el rostro o el gesto. (§22.6)
- **R10.15 `[C]`** Con dos o tres gestos simultáneos, sus indicadores **se muestran uno al lado del otro, máximo tres**. (§22.6)
- **R10.16 `[C]`** Los indicadores **no cambian de color**: la indicación es aparición y desaparición. (§22.6)
- **R10.17 `[C]`** Con el juego **pausado**, los gestos **no ejecutan acciones, excepto el gesto de despausar**, presente en **todos** los controles (ver A3.1). (§22.6)
  - *Nota de actualización y trazabilidad (ver F.8):* En la variante inicial **`Estándar` (`standard`)** —modo fijo de evaluación congelado con pruebas unitarias— `R10.17` aplica de forma estricta. **Excepción documentada:** únicamente cuando `variant == "extended"`, el menú interno y el menú de pausa de 3 opciones admiten navegación facial por flanco (`↑`/`↓` con enfriamiento mínimo de `400 ms`) y confirmación mantenida configurable (`R7.17`), con guarda de liberación de `A` y confirmación doble en *Reiniciar partida*.
- **R10.18 `[C]`** En pausa, **ocultar los indicadores** es preferible si resulta sencillo; si complica, **pueden seguir apareciendo**. Subordinado a viabilidad técnica. (§22.6)
- **R10.19 `[C]`** Al dejar de detectar el rostro, **se liberan inmediatamente todas las entradas activas** para evitar botones presionados. (§25.4)
- **R10.20 `[C]`** La vista de cámara es **local**: **no se almacenan fotografías ni se transmite la imagen facial a un servidor**. (§22.3)

## A11. Estadísticas, telemetría y privacidad

- **R11.1 `[C]`** MOVA registra: tiempo total de juego, tiempo por consola y por juego, gestos más utilizados, gestos reconocidos correctamente y fallidos, frecuencia de uso por perfil y configuraciones más utilizadas. (§26.1)
- **R11.2 `[C]`** El usuario consulta un resumen: **tiempo jugado, juegos más utilizados, gestos más usados**. (§26.2)
- **R11.3 `[C]`** **No** se implementa historial detallado de sesiones. (§26.2)
- **R11.4 `[C]`** Las estadísticas visibles **se conservan localmente y NO se sincronizan** entre PCs. (§26.2)
- **R11.5 `[C]`** Las **recomendaciones personalizadas de juegos** quedan **fuera del alcance inicial**. (§26.2)
- **R11.6 `[C]`** La **telemetría del proyecto** es una categoría **distinta** de las estadísticas del usuario; **no se confunden**. (§26.3)
- **R11.7 `[C]`** **Desactivar desde Ajustes** la recopilación de estadísticas opcionales. Al desactivarla dejan de recopilarse nuevas; los datos anteriores se conservan **solo mientras su uso esté autorizado**, y debe poder **solicitarse su eliminación**. (§26.4)
- **R11.8 `[C]`** Los **datos estrictamente necesarios** al funcionamiento **se distinguen** de las estadísticas opcionales y **no se desactivan** con ellas. (§26.4)
- **R11.9 `[C]`** Con **errores frecuentes de reconocimiento**, MOVA muestra un **aviso informativo**, **sin** sugerir recalibración automáticamente en esta versión. (§26.4)
- **R11.10 `[C]`** Las **referencias biométricas faciales no se sincronizan**; se registran **localmente por equipo**; en un equipo nuevo el usuario decide si **activar y registrar de nuevo**. (§23.2, §24.1)

## A12. Reconocimiento de identidad facial (módulo opcional)

- **R12.1 `[C]`** Módulo **separado y opcional**, asociado a perfiles, para **saludar por el nombre** cuando la coincidencia sea suficientemente confiable. **No es obligatorio** para jugar ni para el funcionamiento principal. (§23.2)
- **R12.2 `[C]`** **No se intenta al iniciar sesión**: el usuario inicia sesión, **selecciona manualmente el perfil** y *entonces* MOVA puede verificar el rostro. (§24.1)
- **R12.3 `[C]`** La referencia se registra **solo con autorización explícita**; **nunca se sube ni se sincroniza**. (§23.2)
- **R12.4 `[C]`** Si no se reconoce —incluidos casos en que la luz o el uso de gafas afecten la detección— MOVA muestra un **saludo genérico** y permite **seleccionar manualmente el perfil**, **sin errores bloqueantes**. (§23.2, §24.1)
- **R12.5 `[C]`** Los archivos JSON o vectores con referencias faciales son **datos biométricos sensibles** y **requieren protección**; se procurará **cifrarlos** con librería existente, **sin desarrollar criptografía propia**, **si es viable** en el tiempo del proyecto. (§23.2)
- **R12.6 `[C]`** Contemplar **consentimiento**, **posibilidad de no activar** y **eliminación** de la referencia. (§23.2)
- **R12.7 `[C]`** El módulo **puede deshabilitarse** si el equipo no cumple sus requisitos; las funciones principales **siguen disponibles**. (§23.2)
- **R12.8 `[P]`** Candidatos: **OpenCV SFace + YuNet**, sin entrenamiento propio. **Alternativa por validar.** La sincronización de referencias biométricas entre equipos **queda como idea por definir** y, si no se aprueba o no cabe, **se excluye**. (§23.2, §23.5)

## A13. Recomendaciones y consentimiento

- **R13.1 `[C]`** Las recomendaciones son una **función en línea**; el juego y el reconocimiento local **no dependen** de ellas. (§11)
- **R13.2 `[C]`** Con **consentimiento opcional** se pueden enviar **datos estructurados con parámetros de configuraciones y asociaciones de gesto-acción**, ligados a juego, consola/control y entrada. (§11)
- **R13.3 `[C]`** **No se envían imágenes ni vídeos de la cámara** para recomendaciones: solo los **parámetros** necesarios. (§11)
- **R13.4 `[C]`** Hay un **acuerdo de tratamiento** para el servicio y una **autorización separada y opcional** para compartir configuraciones con fines estadísticos. **Debe poder retirarse.** (§11)
- **R13.5 `[C]`** El servicio analiza patrones por juego/acción/consola y ofrece sugerencias. **Las recomendaciones son opcionales**: el jugador decide; **no se aplican silenciosamente**. (§11)
- **R13.6 `[C]`** Se puede **guardar una recomendación en favoritos sin aplicarla ni descargar nada**. (§11)
- **R13.7 `[C]`** Los favoritos **se guardan localmente** y **pueden sincronizarse** entre dispositivos con conexión. (§11)
- **R13.8 `[C]`** Las recomendaciones descargadas **pueden conservarse localmente** para consulta sin conexión. (§11)
- **R13.9 `[C]`** Sin conexión **no se muestran nuevas recomendaciones**; lo local sigue funcionando. (§11)
- **R13.10 `[C]`** El servicio remoto usará **bases de datos relacionales distribuidas** (decisión conceptual); **tecnologías concretas por definir**. (§11)
- **R13.11 `[C]`** MOVA muestra **recomendaciones de gestos durante la configuración** y permite **consultar alternativas después**; **no se aplican automáticamente**. (§24.4)
- **R13.12 `[P]`** **Qué datos mínimos** se comparten y **cómo se retira el consentimiento** (§16): el retiro debe ser **efectivo y verificable**, y los datos ya compartidos **se anonimizan o se eliminan** según la política declarada.

## A14. Sincronización de configuraciones e instalación de juegos

- **R14.1 `[C]`** La **configuración local es necesaria** para el funcionamiento offline. (§12)
- **R14.2 `[C]`** Al iniciar sesión en un computador, MOVA **descarga las configuraciones sincronizadas**, generales y específicas. (§24.6)
- **R14.3 `[C]`** **No** se sincroniza el último juego utilizado ni la última configuración como estado de uso reciente. (§24.6)
- **R14.4 `[C]`** Si hay **juegos asociados no instalados**, MOVA **presenta la lista y pregunta cuáles instalar**. (§24.6)
- **R14.5 `[C]`** La instalación **solo desde fuentes autorizadas** y con **contenido de licencia abierta y distribuible**. (§24.6, §23.4, R1.11)
- **R14.6 `[C]`** Para los juegos instalados, MOVA **vincula la configuración previamente asociada**. (§24.6)
- **R14.7 `[C]`** Las **configuraciones de juegos no instalados permanecen** en la biblioteca, **listas para asociarse después**. (§24.6)
- **R14.8 `[C]`** **Descargar configuraciones e instalar juegos son procesos distintos.** (§24.6)
- **R14.9 `[P]`** **Versiones y conflictos**: se diseñan después; **sin sobrescrituras silenciosas ni duplicados**. (§12, §16)

## A15. Modo «Jugar sin gestos» `[C]`

- **R15.1 `[C]`** La opción **«Jugar sin gestos (teclado)»** es **siempre visible** en la **pantalla previa al juego** (donde se elige el título, la configuración y el botón *Jugar*), como **botón o interruptor claramente rotulado**. No es una función oculta ni de modo desarrollo. (18-nov)
- **R15.2 `[C]`** Al activarla: **se salta la prueba previa de gestos** y **no se abre la ventana flotante de cámara**. El juego se inicia **directamente controlado con el teclado estándar**.
- **R15.3 `[C]`** **Confirmación ligera, no modal**: con el modo activo, la pantalla previa muestra una **línea de confirmación visible** («Se iniciará sin reconocimiento de gestos») junto al botón *Jugar*; no hay una ventana de confirmación adicional que interrumpa. (Compatibiliza la respuesta del usuario «sí pide confirmación» con la de no añadir ventana extra: es una confirmación en línea, siempre visible, sin diálogo.)
- **R15.4 `[C]`** La partida se **registra como "sin gestos"**, de modo que las métricas de la evaluación **puedan distinguir** partidas con y sin reconocimiento (y usarlas en las pruebas comparativas).
- **R15.5 `[C]`** Al terminar una partida sin gestos, el flujo de **configuración temporal** (B9.2) **no se aplica**: no hay configuración de gestos que guardar. Se registra la estadística de uso normalmente.

---

# PARTE B — FLUJOS

> **Todos los flujos incluyen sus ramas de error** (§14: "Las excepciones y errores se documentarán dentro de los flujos").

## B1. Inicio: registro, inicio de sesión y recuperación

**B1.1 Apertura** `[C]` Sin sesión activa → **Registrarse / Iniciar sesión** + **«¿Olvidaste tu contraseña?»**. Ambos caminos principales **requieren Internet**.
- *Error:* sin Internet → se informa que el acceso a la cuenta requiere conexión; **el programa no se cierra** y se ofrece reintentar.

**B1.2 Registro** `[C]`` Nombre completo, usuario, **fecha de nacimiento (obligatoria)**, correo, contraseña, confirmación, género **opcional**. Validación en vivo de edad ≥ 18 (si es menor, **el registro no se completa**). Contraseña ≠ confirmación → error en campo. Correo/usuario existente → mensaje + enlace a recuperación. Envío → correo con **código de verificación**.

**B1.3 Verificación de correo** `[C]` Código correcto → **verificación completada** y **sesión automática** → pantalla principal, sin volver a pedir credenciales. Código incorrecto o vencido → mensaje claro + opción de **reenviar**. Correo que no llega → campo de reenvío y enlace a recuperación.

**B1.4 Inicio de sesión** `[C]` Credenciales correctas → **«¡Bienvenido, [nombre de usuario]!»** visible **4 segundos** → pantalla principal. Credenciales incorrectas → mensaje **genérico** (no distinguir usuario inexistente de contraseña errónea).

**B1.5 Recuperación de contraseña** `[C]` Correo → se envía **enlace con vigencia limitada** → nueva contraseña + **confirmación**. Enlace vencido → mensaje + solicitar uno nuevo.

**B1.6 Orden de saludo y perfil** `[DP]` **login → saludo de usuario (4 s) → selección manual de perfil → verificación facial opcional (B11) → pantalla principal.** Base: §4.1 + §24.1 no se contradicen. *Punto único de cambio: `auth/flow.py`.*

## B2. Gestión de perfiles de jugador

**B2.1 `[C]`** Una cuenta puede tener **varios perfiles independientes** (§23.1). Desde la pantalla principal: perfil activo (nombre, foto) → «Cambiar perfil» / «Administrar perfiles».

**B2.2 Crear perfil** `[C]` Nombre **obligatorio y único** dentro de la cuenta + **foto o avatar opcional** (la foto es una imagen local; no es biometría). Creación → disponible en el selector. *Error:* nombre duplicado → aviso, se mantiene el formulario.

**B2.3 Eliminar perfil** `[C]` Confirmación **explícita** indicando que **se eliminarán también sus configuraciones generales y específicas** (§24.2). Confirmación → borrado de configuraciones, referencias biométricas locales y estadísticas del perfil. Si era el activo → vuelve al selector. **No** se borran archivos de juego compartidos si **otra cuenta** los tiene vinculados (R4.20).

**B2.4 Eliminar cuenta** `[C]` Confirmación explícita y clara (se elimina cuenta, perfiles, configuraciones sincronizadas y datos asociados **en el servidor**) → borrado local + servidor + **registro de eliminación pendiente** para otros dispositivos: al reconectarse **aplican la eliminación o invalidan los datos** (§24.2). Cierre de sesión y vuelta a la pantalla de acceso.

## B3. Pantalla principal

**B3.1 `[C]`** Cabecera: **perfil activo** (nombre, foto) con **cerrar sesión**, acceso a **estadísticas locales básicas** (tiempo jugado, juegos más usados, gestos más usados) y a **Ajustes**.

**B3.2 `[C]`** Cuerpo: las **4 consolas** y, **debajo**, la opción del **control cuadrado simple de 4 direcciones** (prototipo). **No es una quinta consola.** Cada consola con **imagen principal**; en su **zona inferior derecha** la **imagen pequeña del control**; **sobre** ella, la **imagen/indicador del catálogo**.

**B3.3 Hover — control** `[C]` → la imagen pequeña **se amplía** mostrando la **distribución de botones** (A3.1).

**B3.4 Hover — catálogo** `[C]` → ventana emergente informativa con la **lista de juegos** de esa consola: primero los **probados y aprobados**, luego los **sin probar** agregados por el equipo, cada uno **marcado**. **Solo lectura: no inicia partidas.** (§13.2, R3.11)

**B3.5 Clic en la imagen principal** `[C]` Primera vez → **B4**. Ya configurada → **B6**. **Cada consola tiene su propio estado de primera configuración** (§13.4).

**B3.6 Clic en el control cuadrado** `[C]` → configuración simplificada a 4 direcciones (B4) → lista de minijuegos (B6).

**B3.7 `[P]`** La barra superior / área de Ajustes **no está decidida** (§14). Por defecto: perfil, estadísticas, ajustes y cerrar sesión. *Punto único: `ui/home/header.py`.*

## B4. Primera configuración de una consola

**B4.0 Captura de la pose neutral** `[DP]`
1. Al abrir la pantalla de configuración de un control, **antes de calibrar el primer botón**, MOVA pide: **2 segundos mirando al frente, en reposo**.
2. Ese vector se guarda como **referencia neutral** del control y sirve de base para la **zona muerta** (A7.16) y para la **comprobación de compatibilidad** (R6.7, B7.3).
3. *Error:* no se detecta rostro o la pose no es estable → se avisa y se repite; **no** se puede pasar a la calibración sin referencia neutral.

**B4.1 `[C]`** Pantalla dividida en **dos mitades**.

**B4.2 Mitad izquierda — guías visuales** `[C]` **Solo visibles si hay conexión.** **Opcionales**: si se elige una guía, MOVA espera un gesto **aproximado** al ejemplo, sin coincidencia exacta (diferencias faciales y de flexibilidad entre personas). **La guía NO sustituye la calibración**: siempre se capturan las **8 muestras**. *Error:* sin Internet → mitad vacía con aviso; el flujo continúa sin guía.

**B4.3 Mitad derecha — control** `[C]` **Imagen grande del control** + título **«Configuración general de la consola [nombre]»**. El jugador **selecciona cada botón por separado** → **pantalla grande dedicada** (B5) → al terminar, la pantalla se **cierra** y se vuelve a la vista del control. Al completar el control → **asignar nombre único** (obligatorio, R4.3/R4.4) → **B6**. *Error:* nombre vacío o duplicado → no se puede continuar; mensaje con los nombres ya usados en esa consola.

**B4.4 `[C]`** Esta configuración inicial aparece **solo la primera vez** por consola; después se entra directo a la pantalla de juegos.

## B5. Configuración de un botón (calibración)

**B5.1 Apertura** `[C]` Pantalla grande dedicada al botón, con su **etiqueta recordatoria** visible.

**B5.2 Captura** `[C]`
1. **8 muestras**, de **2 segundos** cada una (R7.2, R7.3).
2. Cada muestra se resume en **un vector** (R7.4).
3. **Cuenta regresiva/aviso antes de cada muestra** (R7.5).
4. **Desde la 5.ª muestra** se evalúa la consistencia (R7.7).
5. Muestra **muy diferente del patrón** → **se rechaza** y se **repite** (R7.8).
6. **4 rechazos acumulados** (consecutivos o no) → **reinicio inmediato** de ese botón (R7.9).
7. Conjunto demasiado distinto sin patrón consistente → **empezar de nuevo** con ese botón (R7.10).
- *Error:* **pérdida de rostro durante los 2 s** → la muestra **se invalida y se repite**; **no cuenta como rechazo** (R7.6).
- *Error:* cámara no disponible o **permiso denegado** → mensaje explícito con instrucciones; la calibración no puede empezar.

**B5.3 Etiqueta** `[C]` **Obligatoria**, **máx. 30 caracteres**, **solo letras, números, espacios, tildes y ñ**; **sin símbolos especiales**. **Puramente visual: no altera ni determina el reconocimiento.** Ejemplos válidos: «Girar cabeza izquierda», «Abrir la boca», «Señal de ataque 2». **Editable después sin recalibrar.**

**B5.4 Cierre** `[C]` La pantalla dedicada se cierra y se vuelve a la vista del control.

**B5.5 Guardado** `[C]` El patrón calibrado **no se auto-modifica** durante la partida ni se sobrescribe sin confirmación.

## B6. Pantalla de juegos de la consola

**B6.1 `[C]`** Lista de **juegos probados y aprobados** (y los **sin probar** marcados como tales) con **buscador** y **favoritos**. Para el **control cuadrado** → **lista separada de minijuegos propios**. (§13.5, §13.1, R3.11)

**B6.2 Selección de configuración** `[C]` Se ofrece **primero la última configuración utilizada** para ese juego; opciones: usarla, elegir otra del mismo control, **crear una nueva**, o **iniciar con configuración temporal**. Enlazar/desenlazar y cambiar la configuración vigente **desde el menú del juego**, sin repetir la configuración. (R4.7–R4.9, R4.17)

**B6.3 `[C]`** Pulsar **«Jugar»** ejecuta **obligatoriamente B7**.

**B6.4 «Jugar sin gestos»** `[C]` Opción alternativa en el menú previo: inicia la partida **sin reconocimiento facial** (p. ej. con teclado) y **marca la partida como "sin gestos"** para las métricas. (§A15)

**B6.5 `[P]`** **Dimensiones de las ventanas** (menú de consola, pantalla de juegos, pantalla de botón) pendientes (§13.2, §14). Por defecto: no maximizadas, dimensionadas al contenido. *Punto único: `ui/theme/layout.py`.*

## B7. Prueba previa obligatoria

**B7.1 `[C]`** Se ejecuta **siempre** antes de abrir el juego, **aunque ya se haya aprobado en la misma sesión**.

**B7.2 `[C]`** Se abre la **ventana flotante de cámara** en la **esquina superior izquierda**, tamaño fijo, no redimensionable.

**B7.3 Comprobación de referencia neutral** `[C]`
- Compatible → se continúa con la prueba de gestos.
- **No compatible** → MOVA **no reemplaza automáticamente** ninguna configuración: informa y pregunta. Opciones: **recalibrar una configuración nueva** (conservando la anterior), **usar otra configuración existente**, o **cancelar** y volver a B6. (R6.9)

**B7.4 `[C]`** Se piden los gestos **uno por uno**; el botón evaluado y su **etiqueta** se muestran en la **parte superior izquierda**. **MOVA no inventa el nombre del gesto** (D-04 resuelto): el jugador reconoce su gesto por la etiqueta que escribió.

**B7.5 `[C]`** Por botón: **máximo 2 intentos**.
- Acierto → botón **en verde** + **«¡Reconocido!»** → siguiente.
- Falla de ambos → **la prueba termina**, se vuelve al **menú del juego** (B6) con la configuración visible y el botón de iniciar. (R8.5)
- **El contador no se reinicia** al cerrar y reabrir la pantalla. (R8.6)

**B7.6 `[DP]`** Tras el fallo, MOVA ofrece **recalibrar solo ese botón** (sobrescribiendo solo su clave en el archivo de configuración, R4.22) **o probar con otra configuración**. (DP-05)

**B7.7 `[C]`** **No hay pantalla de resumen final**: completar el recorrido de todos los botones **aprueba** la prueba.

**B7.8 `[C]`** Con el juego **pausado**, los gestos no actúan salvo el de despausar.

## B8. Partida

**B8.1 `[C]`** Ventana de cámara **always-on-top**, tamaño fijo, sin cerrar ni minimizar, borde discreto, sin textos de estado; indicadores circulares (máx. 3) que aparecen/desaparecen con el gesto, sin cambio de color.

**B8.2 `[C]`** Se envían **entradas de control estándar**; MOVA **no** interpreta la semántica de los botones dentro del juego.

**B8.3 `[C]`** **Pérdida de rostro → liberación inmediata de todas las entradas** + desaparición de indicadores; **el juego NO se pausa**.

**B8.4 `[C]`** En pausa: solo el gesto de despausar actúa; los indicadores se ocultan si la implementación lo permite.

**B8.5 `[C]`** La ventana de cámara **vuelve a la esquina superior izquierda** en cada partida nueva.

**B8.6 `[C]`** Los menús del propio juego siguen con la cámara visible.

**B8.7 `[C]`** Al **cerrar el juego** (o ante **cierre inesperado del emulador**), se **liberan todas las entradas** y se cierra la ventana de cámara. (R9.4)

## B9. Cierre de partida y configuración temporal

**B9.1 `[C]`** Al cerrar el juego se cierra la ventana de cámara y el juego/emulador.

**B9.2 `[C]`** Si se usó una **configuración temporal**, MOVA pregunta: **guardarla para este juego** / **asociarla a varios juegos** / **reemplazar la configuración general** (con **confirmación explícita** y mostrando qué juegos usa la general) / **descartarla** (→ **se elimina**).

**B9.3 `[C]`** Al guardar se solicita **nombre** (obligatorio y único en la consola).

**B9.4 `[C]`** Con una configuración **guardada** (no temporal), al cerrar no se pregunta nada sobre configuraciones; solo se registra la estadística.

**B9.5 `[C]`** Los cambios de configuración local **se guardan localmente antes** de intentar sincronizar.

## B10. Gestión de configuraciones

**B10.1 `[C]`** Lista con **buscador** y **sin** fechas de creación/modificación.

**B10.2 Ver detalle** `[C]` Nombre, consola, **juegos asociados**, etiqueta por botón.

**B10.3 Editar** `[C]`
1. Muestra **qué juegos utilizan** la configuración.
2. Al guardar cambios en una configuración asociada: diálogo **«aplicar a este juego / a todos los juegos vinculados»**. Con "este juego" se crea una configuración **independiente** y la original y los demás juegos quedan **sin cambios**.
3. **Las muestras de un botón no se auto-modifican**: recalibrar exige el flujo explícito de B5 y confirmación.

**B10.4 Recalibrar un botón concreto** `[C]` Desde el detalle de una configuración se puede **recalibrar un solo botón**: se capturan de nuevo sus **8 muestras × 2 s**, **solo se sobrescribe esa clave** del diccionario de la configuración, el resto del archivo **no se toca**, y el clasificador **se recarga** sin recalibrar nada más. (R4.22)

**B10.5 Renombrar** `[C]` Validación de **unicidad** en la consola.

**B10.6 Eliminar** `[C]` Advertencia previa indicando **cuántos y qué juegos** quedarán sin configuración. Tras eliminar, esos juegos **quedan sin configuración** y al iniciarlos **MOVA pide seleccionar o crear otra**.

**B10.7 `[C]`** **No hay acción de "duplicar"**: la variante se crea editando y decidiendo el alcance.

**B10.8 `[C]`** Una configuración puede asociarse a **varios juegos**; un juego puede tener **varias**.

**B10.9 `[C]`** **Etapa 2** (fuera del prototipo, soportada por el diseño): reutilizar una configuración asociada a otro juego y editar con gestión de asociación.

## B11. Módulo opcional de identidad facial

**B11.1 `[C]`** En la pantalla de perfil: **Activar reconocimiento facial** → **consentimiento explícito** → captura de la referencia → guardado **local** (cifrado si es viable).

**B11.2 `[C]`** Al entrar al perfil con el módulo activo, MOVA **intenta** verificar el rostro: coincidencia confiable → **saludo personalizado**; sin coincidencia, función desactivada o condiciones adversas (gafas, luz) → **saludo genérico** y **selección manual**, **sin errores bloqueantes**.

**B11.3 `[C]`** La referencia **nunca se sube ni se sincroniza**. En un equipo nuevo, el usuario **decide** si activarla y registrarla de nuevo.

**B11.4 `[C]`** Acciones: **desactivar**, **volver a registrar**, **eliminar la referencia**.

**B11.5 `[C]`** Si el equipo no cumple los requisitos del módulo, este **queda deshabilitado** y el resto de MOVA sigue operativo.

## B12. Offline, reconexión y sesión invalidada

**B12.1 Pérdida de conexión** `[C]` El juego **continúa**; lo local funciona; **no** se muestran nuevas recomendaciones en línea. Al reconectar, se sincroniza la cola **solo si la sesión sigue autorizada**.

**B12.2 Reconexión con sesión autorizada** `[C]` Se envía la cola pendiente; ante conflicto con cambios remotos, **se pregunta al usuario** (nunca sobrescritura silenciosa).

**B12.3 Reconexión con sesión invalidada** `[C]` Aviso de **sesión cerrada**; los cambios pendientes **se descartan y no se envían**; la cola **no se mezcla** con la sesión nueva; **las configuraciones guardadas se conservan**; la sesión queda **cerrada/bloqueada**.

**B12.4 Cambio de sesión en otro dispositivo** `[C]` El equipo anterior muestra el aviso **al recuperar conexión**.

## B13. Equipo nuevo: sincronización e instalación de juegos

**B13.1 `[C]`** Al iniciar sesión donde la cuenta aún no se ha usado: MOVA **descarga las configuraciones sincronizadas** (generales y específicas). **No** se sincroniza el último juego/configuración usados.

**B13.2 `[C]`** Se **compara** la lista de juegos asociados con los juegos instalados en el equipo.

**B13.3 `[C]`** Si hay juegos asociados **no instalados** → MOVA **presenta la lista y pregunta cuáles instalar**.

**B13.4 `[C]`** Para cada juego aceptado: descarga **solo de fuentes autorizadas** con **licencia abierta**; al instalar, **se vincula la configuración asociada**.

**B13.5 `[C]`** Las **configuraciones de los juegos no instalados permanecen** en la biblioteca. Descargar configuraciones e instalar juegos son **procesos distintos**.

**B13.6 `[C]`** El **estado de primera configuración** de cada consola es **local del equipo** → un equipo nuevo vuelve a pasar por B4.

**B13.7 Errores** `[P]` Descarga fallida → reintento; el juego queda "no instalado" y su configuración sigue en la biblioteca. Sin permisos de escritura → aviso y se continúa con lo instalado. Juego no disponible en la fuente autorizada → marcado **No verificado / no disponible**, no offered como jugable.

## B14. Ajustes

**B14.1 `[C]`** **Estadísticas opcionales: activar/desactivar**. Al desactivar, cesa la recopilación; los datos anteriores se conservan **mientras su uso esté autorizado** y puede **solicitarse su eliminación**.

**B14.2 `[C]`** **Telemetría del proyecto**: control **separado y claramente etiquetado** frente a las estadísticas del usuario. `[P]` Texto exacto del consentimiento y campos enviados pendientes (R13.12).

**B14.3 `[C]`** **Cuenta**: perfil, correo, **eliminar cuenta**, **eliminar perfil**.

**B14.4 `[C]`** **Identidad facial**: activar/desactivar, re-registrar, eliminar referencia.

**B14.5 `[C]`** **Recomendaciones**: activar/desactivar la compartición y **retirar la autorización**.

**B14.6 `[C]`** **Sensibilidad de reconocimiento**: ajuste **general por configuración**, no por gesto, que controla la **barrera 2** del filtro anti-falsos positivos (A7.16).

## B15. Cerrar sesión

**B15.1 `[C]`** Desde el perfil de la cabecera → **confirmación** → cierre de sesión.
1. Partida abierta → se avisa y se cierra primero (B9).
2. Configuración temporal sin decidir → se ejecuta B9.2 antes de salir.
3. Los cambios locales **guardados** se conservan; la cola pendiente **se descarta** para sincronización.
4. Retorno a la pantalla de acceso; para volver a entrar **hace falta Internet**.

## B16. Catálogo: favoritos, buscador y descarga

**B16.1 `[C]`** Buscador por nombre. Favoritos: marcar/desmarcar; **se guardan localmente** y **pueden sincronizarse** entre dispositivos con conexión.

**B16.2 Estados visibles** `[C]` Cada título muestra su estado: **Probado y aprobado / No verificado / Incompatible**. El catálogo incluye **probados** y **sin probar agregados por el equipo**, ambos **marcados explícitamente**; en ningún caso se presenta como compatible un título no verificado.

**B16.3 Descarga** `[C]` El enlace apunta a una ubicación administrada por el proyecto o a una fuente oficial/repositorio autorizado; **el programa no empaqueta los instaladores**; **solo contenido de licencia abierta y distribuible**.

---

# PARTE C — ARQUITECTURA Y TECNOLOGÍA

## C1. Capas obligatorias (R9.9)

```
  [ Captura ]         cámara → fotogramas 640×480 @ 20 fps (hilo propio, cola acotada)
        ↓
  [ Reconocimiento ]  landmarks → normalización geométrica → vector por fotograma
                     → RESUMEN por muestra (mediana de 2 s) → patrones por botón
                     → EVALUACIÓN INDEPENDIENTE POR BOTÓN → {botón: similitud}
        ↓
  [ Gestor de acciones ]  3 barreras anti-falsos + tope de 3 activas + releasing
        ↓
  [ Adaptador de entradas ]  entrada lógica → entrada del control virtual (RetroPad)
        ↓
  [ Ejecución ]  RetroArch (núcleo por consola)  |  minijuego propio (Pygame)
```

Reglas de acoplamiento:
- Ninguna capa conoce la clase concreta de la siguiente: **interfaces** `FaceProvider`, `GestureClassifier`, `InputSink`, `GameRunner`.
- El reconocedor **no** importa nada de la UI: se prueba por separado.
- La UI **nunca** espera al reconocedor: el hilo de inferencia publica estado.
- La capa de emulación **no** conoce el significado semántico de los botones.

## C2. Stack

| Capa | Tecnología | Motivo |
|---|---|---|
| Lenguaje | **Python** | `[C]` |
| Plataforma | **Windows 10 (1809+) / Windows 11, 64 bits** | `[DP-06]` |
| GUI | **PySide6 (Qt 6)**, `pyside6-essentials` | `[C]` — overlay always-on-top/frameless nativo; hilos y temporizadores de alta precisión |
| Overlay de cámara | `Qt.Tool` + `WindowStaysOnTopHint` + `WA_TranslucentBackground`, **sin marco**, tamaño fijo | R10.3–R10.10 |
| Captura facial | **MediaPipe Face Landmarker (lite)** | `[P]` §21.2; aislado tras `FaceProvider` |
| Clasificador | **KNN 1-vecino, evaluación independiente por botón** | `[C]` R7.13 — único diseño compatible con 3 acciones simultáneas |
| Emulación | **RetroArch** + núcleos (`nes`, `snes9x`, `genesis_plus_gx`, `stella`) | `[C]` §21.1 |
| Inyección | **Teclado → RetroPad con `SendInput`/scancodes**; respaldo **ViGEm/XInput** | `[C]` R9.12 — `pyautogui` queda descartado |
| Minijuegos | **Pygame**, con el contrato de minijuego (Parte F) | R9.8 |
| Persistencia | **SQLite** por perfil/cuenta + caché en memoria | Offline, búsqueda, cola de cambios |
| Backend | **Supabase**: PostgreSQL + Auth + `supabase-py`; tabla `active_sessions` + **RLS** para la sesión única | R2.26–R2.29 — verificación por correo, recuperación y base de datos sin servidor propio |
| Empaquetado | **PyInstaller (onedir)** o Nuitka + instalador | — |

## C3. Presupuesto de recursos

| Métrica | Objetivo |
|---|---|
| RAM en reposo | ≤ 150 MB |
| RAM durante partida | ≤ 250 MB |
| CPU | ≤ 1 núcleo; < 30 % medio con reconocimiento a 20 fps |
| Disco | ≤ 500 MB (runtime + modelo + emulador + catálogo) |
| Arranque en frío | ≤ 3 s hasta la pantalla principal |
| Latencia gesto → entrada | ≤ 120 ms de extremo a extremo (§19 reporta 112 ms de referencia) |

Reglas de implementación:
- Reconocimiento a **640×480** y **20 fps** (configurable 15–30). A 15 fps la latencia de cuantización sube a ~66 ms; a 30 fps baja a ~33 ms, a costa de CPU.
- Hilo de inferencia **separado**, con **cola acotada** (se descartan fotogramas antiguos: no se acumula latencia).
- **Nunca** inferir en el hilo de la UI.
- Modelo *lite`; sin GPU obligatoria.
- El consumo dominante es **MediaPipe/OpenCV**, no la interfaz: el ajuste fino está en resolución, fps y modelo.

## C4. Prueba de concepto obligatoria (criterio de aceptación)

1. Verificar SO, procesador, memoria, cámara y permisos. ✔
2. Instalar RetroArch + un núcleo compatible. ✔
3. Lanzar un juego legalmente disponible y comprobar el envío de entradas (mantener, soltar, combinar dos o tres) **usando `SendInput`**, y comparar con `pyautogui` para justificar la elección. ✔ → valida R9.5 (1) y (2)
4. Abrir la cámara y comprobar que Face Landmarker mantiene landmarks a 640×480 en tiempo real. ✔
5. Mapear un gesto voluntario a una entrada y medir **reconocimiento, falsas activaciones y latencia** **con las 3 barreras activas**. ✔
6. Probar **pérdida de rostro/cámara** y verificar la liberación segura de entradas. ✔ → valida R9.4, R10.19
7. Medir **recarga del clasificador** tras recalibrar un botón (debe ser inmediata). ✔ → valida R4.22
8. **Registrar**: SO, versión de RetroArch, núcleo, juego con licencia adecuada, hardware, configuración y resultados. **No presentar el prototipo como exitoso hasta ejecutar y documentar estas pruebas.** ✔

**Criterio de salida para Atari 2600:** si el núcleo `stella` no supera las 4 validaciones de R9.5, se **documenta la limitación** y se evalúa dejar Atari fuera (D-11).

## C5. Validaciones por consola y por juego

| # | Validación | Criterio de aceptación |
|---|---|---|
| 1 | Correspondencia de botones | La entrada llega al botón/dirección correcta |
| 2 | Presionar y liberar | Ambos estados se envían; **cero botones atascados** tras 30 s continuo |
| 3 | Navegación de menús | Funciona en menús del emulador **y** del juego; las diferencias se documentan |
| 4 | Compatibilidad con el emulador | El mecanismo de envío funciona en esa plataforma |

---

# PARTE D — PENDIENTES REGISTRADOS

| # | Pendiente | Ref. | Cómo debe quedar en el código |
|---|---|---|---|
| D-01 | Umbrales matemáticos de rechazo de muestras y de consistencia | §9, §16 | **Parámetros configurables**, con valor por defecto provisional |
| D-02 | KNN frente a alternativas | §16 | Interfaz `GestureClassifier` intercambiable (el diseño por botón de R7.13 se conserva sea cual sea el algoritmo) |
| D-03 | Variante concreta de MediaPipe | §8 | Interfaz `FaceProvider` intercambiable |
| D-04 | ~~Cómo nombrar el gesto~~ | §22.2 | **RESUELTO**: botón + **etiqueta escrita por el jugador**. MOVA **no** define vocabulario de gestos: los gestos son libres por diseño y nombrarlos automáticamente exigiría entrenamiento yLimitaría el alcance. El sistema funciona desde el primer uso, **sin Internet** |
| D-05 | Cifrado local de referencias biométricas | §23.2 | Módulo opcional con degradación elegante |
| D-06 | Sincronización de referencias biométricas entre equipos | §23.2 | **No implementado** salvo decisión expresa |
| D-07 | Versiones y detección de conflictos entre dispositivos | §12, §16 | Detección de conflicto + pregunta al usuario; **nunca** sobrescritura silenciosa |
| D-08 | Política de cambios pendientes | §16 | Resuelto por §24.5: se descartan, no se envían |
| D-09 | Datos mínimos compartidos y mecánica de retiro del consentimiento | §16 | Retiro efectivo + política declarada (R13.12) |
| D-10 | Criterios verificables de los estados del catálogo | §16 | **RESUELTO**: los 4 criterios de R3.13 + registro por núcleo, juego, entradas, resultado y licencia |
| D-11 | ¿Atari 2600 se mantiene? | §2 vs §23.4 | DP-04: se mantiene, condicionado al criterio de salida de C4 |
| D-12 | Modalidades de pulsación (pulso, repetición, mantenido) | §25.3 | No obligatorias en v1; hueco reservado en `InputSink` |
| D-13 | Dimensiones de ventanas | §13.2, §14 | `ui/theme/layout.py` |
| D-14 | Barra superior de la pantalla principal | §14 | `ui/home/header.py` |
| D-15 | Lista final de juegos del catálogo y enlaces | §23.4, §16 | Meta ≥5 por consola; **sin** contenido sin licencia abierta |
| D-16 | Lista final de los 15 artículos de la matriz | §15 | No afecta al código |
| D-17 | **Lista definitiva de minijuegos** para el control de 4 direcciones | 18-nov | **RESUELTO**: Culebrita, 2048, Sokoban, Pong y Tres en raya (con pulsación mantenida). Plataformas tipo Mario queda como `[P]` → **D-23** |
| D-18 | **Botones exactos del SNES** (¿Y o X?) y **Atari** (¿5 o 6 entradas?) | A3.1 | **RESUELTO**: SNES = ↑↓←→ + A, B, Y, Start (fuera X, Select, L, R); Atari = **6 entradas** (↑↓←→ + Fuego + Pausa/Select) |
| D-19 | **Versiones de Windows** soportadas | 18-nov | **RESUELTO**: Windows 10 1809+ y Windows 11, **64 bits** |
| D-20 | Detalles del modo **«Jugar sin gestos»** | A15 | **RESUELTO**: siempre visible, salta la prueba previa **y no abre la ventana de cámara**, confirmación ligera en línea (no modal), y la partida se registra como «sin gestos» |
| D-21 | **Licencia concreta del proyecto** | R1.11 | **RESUELTO**: **MIT** |
| D-22 | Dónde vive el **backend de cuentas** y su modelo de datos | §11, §24.6 | **RESUELTO**: **Supabase** (PostgreSQL + Auth + `supabase-py`), con tabla `active_sessions` para la sesión única y **RLS** por `user_id` (R2.26–R2.29) |
| D-23 | **Alcance del minijuego de plataformas** | F.5 | **RESUELTO: FUERA DE ALCANCE** — descartado para no complicar el prototipo. No se reabre sin decisión expresa |
| D-24 | **Reglas de la variante de tres en raya** | F.6.1, F.8 | **RESUELTO**: 3×3 clásico, por turnos contra CPU básica, gana quien alinee 3, cursor ↑↓←→ y `A` mantenida 600 ms. La CPU debe ser **simple, no Minimax**, para no contaminar la medición de gestos. *Nota de actualización (trazabilidad):* esta regla permanece congelada en la variante inicial **`Estándar` (`standard`)** (`Triqui` Nivel 1 simple con pruebas unitarias); únicamente en **`Extendido` (`extended`)** se ofrecen 3 niveles y **Minimax 85 %** existe solo como Nivel 3 opcional (ver F.8) |
| D-25 | **Límites del plan gratuito de Supabase** | R2.30 | **RESUELTO**: en desarrollo el SMTP por defecto basta; para la ronda de evaluación, configurar **Resend o Brevo** en *Settings → Auth → SMTP* (5 min) |
| D-26 | **Ratificar el control del prototipo de 6 entradas** | A3.2, C-08 | **RESUELTO y ratificado** (18-nov) |
| D-27 | **Actualización del Registro Maestro** | §17 | **CERRADO**: parche **aplicado el 18-nov-2026** por orden expresa del usuario. Cambios en §2, §8, §9, §13.x, §14, §16, §20/§21, §22.2, §23.4 + nuevas §27 y §28. Ver **PARTE G** para el detalle |
| D-28 | **Protocolo de evaluación** (tareas, repeticiones, instrumento de usabilidad, métricas) | §20.2 | **APLAZADO POR DECISIÓN DEL USUARIO**: se define **después** de que la prueba de concepto y el primer minijuego (La culebrita) estén funcionando, para medir latencias y errores reales |

---

# PARTE E — TRAZABILIDAD

| Sección MD | Cubierta en |
|---|---|
| §1 Propósito y alcance | R1.1, R1.2, R1.12, R13.1 |
| §2 Consolas y controles | R3.1–R3.4, A3.1 |
| §3 Catálogo y juegos | R3.5–R3.18, B3.4, B16 |
| §4 Cuentas, sesiones y datos | R2.1–R2.21, B1, B2, B12 |
| §5 Instalación y compartición local | R4.20, R4.21 |
| §6 Perfiles y configuraciones | R4.1–R4.22, B10 |
| §7 Configuraciones temporales | R5.1–R5.5, B9.2 |
| §8 Captura y normalización | R6.1–R6.15, B4.0, B7.3 |
| §9 Muestras y validación | R7.1–R7.15, A7.16, B5.2 |
| §10 Prueba previa y fallos | R8.1–R8.10, B7 |
| §11 Recomendaciones y favoritos | R13.1–R13.12 |
| §12 Persistencia y sincronización | R2.15–R2.17, R14.1, R14.9 |
| §13 Pantallas y flujos | B3–B9 |
| §13.1 Control cuadrado y minijuegos | B3.6, B6.1, R9.8, Parte F |
| §14 Principios de alcance | §0.1, B3.7, B6.5, D-13, D-14 |
| §15 Bibliografía | D-16 |
| §16 Pendientes | D-01–D-22 |
| §17 Reglas de actualización | §0.1, §0.3 |
| §18–§19 Artículo semilla | C3 (latencia), Parte F (tarea Simon) |
| §20 Estado del arte y requisitos de diseño | R6.5, R6.11, R6.15, R9.4–R9.12, R12.x, A7.16 |
| §21 Emulador y MediaPipe | C1, C2, C4, D-02, D-03 |
| §22 Interfaz y prueba de compatibilidad | R8.x, R10.x, B5.3, B7, D-04 |
| §23 Perfiles, biometría y requisitos | R1.3–R1.12, R2.9, R2.19, R12.x, R3.14, B11 |
| §24 Privacidad, eliminación, catálogo, recomendaciones | R2.22–R2.24, R3.11, R11.10, R13.11, R14.1–R14.8, B2.3, B2.4, B13 |
| §25 Emulación de entradas | R9.1–R9.12, C5 |
| §26 Estadísticas y telemetría | R11.1–R11.9, B3.1, B14.1 |
| Revisiones de terceros (18-nov) | A7.4, A7.5, A7.6, A7.13, A7.16, R9.12, R15.x, A3.1 |

**Cobertura:** 26/26 secciones del MD + las revisiones de terceros + el cierre de decisiones del 18-nov-2026. **207 reglas**, **16 flujos**, stack cerrado (PySide6 + MediaPipe + KNN por botón + RetroArch + Supabase + MIT + GitHub), **27 pendientes**.

---

# PARTE F — ANEXO: minijuegos del control del prototipo

> **Control del prototipo: 6 entradas** (↑ ↓ ← → + **A** + **Start**) — ver A3.2. Con 4 direcciones y sin botón de acción, el catálogo de minijuegos quedaba muy restringido; con `A` y `Start` se abre a un conjunto razonable y, de paso, se cumple R10.17 (gesto de pausa en todos los controles).

## F.1 Criterio de inclusión

Un minijuego es candidato si **todas** sus entradas caben en {↑ ↓ ← → A Start}: como mucho 4 direcciones simultáneas, y **A** / **Start** usados como acción y pausa respectivamente.

## F.2 Lista final de minijuegos

| # | Minijuego | Entradas que usa | Estado |
|---|---|---|---|
| 1 | **La culebrita (Snake)** | ↑ ↓ ← → | `[C]` — ya previsto en §13.1 |
| 2 | **2048** | ↑ ↓ ← → | `[C]` — solo flechas; excelente para medir precisión de gestos discretos |
| 3 | **Sokoban / cajitas** | ↑ ↓ ← → | `[C]` — mover = colocar, sin botón de confirmar |
| 4 | **Pong** | ↑ ↓ (+ A para empezar) | `[C]` — usa 2 de 4; la pelota es automática. Buen primer juego de reacción |
| 5 | **Tres en raya** | ↑ ↓ ← → + **A** mantenida | `[C]` — con **selección por pulsación mantenida** (F.4) |
| 6 | ~~Plataformas tipo Mario~~ | — | **FUERA DE ALCANCE** `[C]` — descartado el 18-nov para no complicar el prototipo (F.5) |

**Total: 5 minijuegos** para el control del prototipo. Las 4 consolas conservan su propio catálogo de juegos (R3.x).

## F.3 Reglas para los minijuegos propios

- **R9.8 `[C]`** El minijuego recibe las entradas por **el mismo puente** que los emuladores: **nunca** accede a la cámara ni al reconocedor directamente.
- **F.3.1 `[C]`** Contrato mínimo de todo minijuego: `reset()`, `handle_event(event)`, `update(dt)`, `draw(surface)`; expone `score`, `score_key`, `game_over`.
- **F.3.2 `[C]`** El marcador de sesión vive en la aplicación; el récord persistente se guarda en un almacén local (`data/scores.json`), **por perfil**.
- **F.3.3 `[P]`** **Interfaz en español**, tema oscuro y arte con **primitivas** (sin imágenes externas): instalador pequeño y licencia abierta (R1.11).
- **F.3.4 `[C]`** La **pausa** de cada minijuego se controla con la entrada **Start**, igual que en los emuladores.

## F.4 Tres en raya: selección por pulsación mantenida

**Idea del usuario (confirmada):** la casilla se selecciona **manteniendo** una misma entrada durante un tiempo definido, y en pantalla aparece **un círculo de carga** que indica el progreso.

**Veredicto técnico: la idea aguanta.** No requiere ninguna técnica nueva de reconocimiento:

1. El gestor de entradas ya sabe **cuánto tiempo lleva activa** cada entrada (R7.17).
2. El minijuego escucha ese estado y **dibuja el círculo de progreso** mientras la entrada se mantiene.
3. Al completar el tiempo, **se coloca la pieza**; al soltar antes, **se cancela**.

**Especificación:**
- **Entrada de confirmación: `A`** (mantener). Las 4 direcciones **mueven el cursor**, no confirman.
- **Duración de la confirmación: 600 ms** `[C]` — valor inicial, **ajustable según los resultados de las pruebas** (rango 300–1500 ms). El círculo se dibuja **alrededor del cursor**.
- **Realimentación inmediata**: al empezar a mantenerse, el círculo **empieza a llenarse**; eso comunica sin texto qué debe hacer el jugador.
- **Cancelación**: soltar antes de completar **cancela** y no coloca nada.
- **Efecto colateral**: **mantener `A` no debe mover el cursor**, y mantener una dirección **no** debe confirmar. La separación es trivial porque son gestos distintos.

**Riesgos y mitigación:** con gestos faciales, **distinguir "mantener" de "pulsar"** depende de la fidelidad del reconocedor. Se mitiga con (a) la barrera temporal de A7.16, que ya exige que el gesto persista 2–3 fotogramas, y (b) el círculo de carga, que da **realimentación visual inmediata**. **Verificar en la prueba de concepto** que un "mantener" de 600 ms se sostiene de forma fiable; si no, **alargar la duración** (y/o exigir un mantenimiento más largo) es un parámetro, no un rediseño.

## F.5 Plataformas «tipo Mario»: **fuera de alcance** `[C]`

**Decisión del usuario (18-nov-2026): se descarta.** El minijuego de plataformas **no se implementa** en el prototipo. Motivo declarado: *no complicar el prototipo*.

**Consecuencias:**
- El control del prototipo de **6 entradas** **sigue siendo necesario** y su justificación no cambia: la aporta el **gesto de pausa** (§22.6) y la **confirmación mantenida del tres en raya** (F.4), no las plataformas.
- La lista final de minijuegos queda en **5** (F.2).
- **No se reabre** salvo decisión expresa posterior del usuario. Si se reabre, applies las reglas de la nota siguiente.

**Nota para el caso de que se reabra** — el mapeo cabía en 6 entradas (← → mover, ↑ saltar, ↓ agacharse, `A` correr/disparar, `Start` pausa), y el alcance mínimo realista era de 3–5 niveles cortos con tiles y un solo tipo de enemigo. **El requisito legal se mantendría íntegro**: el juego **no puede llamarse «Mario»** ni usar personajes, sprites, niveles o música de Nintendo, porque el proyecto es de **código abierto** y publica un catálogo con criterio de licencia abierta (R1.11, R3.15, R3.18). Un plataformas con **nombre, arte, sonidos y niveles originales** cumple; uno con material de Nintendo **rompe la licencia del propio proyecto**. El mismo criterio aplica a todos los minijuegos: los gráficos dibujados con primitivas están bien.

## F.6 Minijuegos que ya tienes

Tu arcade en Pygame (Snake + Tres en Raya) **sirve de base**: cumple el contrato de F.3.1 y su estilo (tema oscuro, HUD compartido, arte por primitivas) encaja con F.3.3.

**Adaptación necesaria del Tres en Raya:** la versión actual necesita **confirmar** una casilla, y el control cuadrado **no tenía** entrada para eso (de ahí el cambio a 6 entradas, A3.2). Hay que **añadir la selección por pulsación mantenida** descrita en F.4, y reconsiderar las **reglas de colocación** (ver abajo).

### F.6.1 Reglas del tres en raya `[C]`

**Definición cerrada (18-nov-2026):**
- **Tablero clásico 3×3.**
- **Por turnos**, jugador contra **CPU básica**.
- **Gana quien alinee 3 fichas** (fila, columna o diagonal).
- El jugador **mueve el cursor con ↑ ↓ ← →**.
- Para **confirmar una casilla, mantiene `A` durante 600 ms** (círculo de carga, F.4).
- **La CPU coloca su ficha automáticamente** después de la jugada del jugador, con una **pequeña pausa** para que el turno se perciba.

**Sobre la «CPU básica» — nota metodológica:** la CPU debe ser **simple y no Minimax**. Razón: en una evaluación de accesibilidad, el objetivo es medir el **reconocimiento de gestos**, no la dificultad del juego. Una CPU fuerte introduce ruido en la medición (el jugador pierde por jugar mal, no por un gesto mal reconocido) y añade carga cognitiva. Una CPU **aleatoria o con regla fija** mantiene la tarea estable y la evaluación, limpia. La CPU Minimax de tu arcade actual **no** debe usarse en el modo de evaluación (sí puede quedar en el modo libre).

**Detalle pendiente `[P]`**: la lógica de **empate** y si la partida muestra **rondas** o una sola.

## F.7 Juegos de consola que NO caben en el control de 4 direcciones

Asteroids, Breakout, Space Invaders, Missile Command, Pac-Man, Tetris, Minesweeper y los de plataformas con botón de correr/disparar **requieren una entrada de acción** que no es una dirección. **No** se pueden añadir al control cuadrado, pero **sí** a los controles de 8 entradas de las consolas, donde ya existe `A`/`Start`.

## F.8 Variantes de minijuegos (`Estándar` vs. `Extendido`) y trazabilidad `[Actualización]`

- **Variantes `Estándar` (`standard`) vs. `Extendido` (`extended`):** Toda sesión inicia siempre en `"standard"`, que constituye el modo fijo de evaluación congelado con pruebas unitarias (`Triqui` Nivel 1 simple conforme a `D-24` y cumplimiento estricto de `R10.17` en pausa). Las partidas y récords se persisten separados por `(juego, variante)` tanto en JSON (`scores.json`, actualización de `F.3.2`) como en SQLite/PostgreSQL mediante la columna `variant`.
- **Excepción documentada en minijuegos extendidos (`R10.17`, `R7.17`):** Únicamente cuando `variant == "extended"`, el menú interno y el menú de pausa de 3 opciones permiten navegación facial por flanco (`↑`/`↓` con enfriamiento mínimo de `400 ms`) y confirmación mantenida configurable (`R7.17`), incorporando guarda de liberación de `A` y confirmación doble en *Reiniciar partida*.
- **Minijuegos extendidos y verificación BFS:**
  - **`Snake`:** 3 tamaños de tablero y manzana dorada temporal.
  - **`Triqui`:** 3 niveles de dificultad; Minimax 85 % únicamente como Nivel 3 opcional en modo extendido (sin alterar el modo `standard` ni `D-24`).
  - **`Pong`:** 3 modos de juego con parachoques deterministas.
  - **`2048`:** tableros `4×4` y `5×5`, función deshacer hasta 3 veces y modo infinito.
  - **`Sokoban`:** 15 niveles originales con modo hielo en los niveles 11–15, todos verificados mediante búsqueda en anchura (**BFS**).


# PARTE G — PARCHE PENDIENTE DEL REGISTRO MAESTRO

> **ESTADO: APLICADO el 18 de noviembre de 2026**, por orden expresa del usuario («actualiza ya»). Este anexo se conserva como **traza de qué se cambió** y para futuras revisiones del MD. El archivo resultante es `Registro_Maestro_MOVA.md`; el adjunto original se dejó intacto como copia de origen.
>
> **Regla §17 del MD:** solo se cambian decisiones confirmadas por el usuario o cuando este pide expresamente incorporarlas. Todas las de esta parte **están confirmadas**.

## G.1 Cambios puntuales en secciones existentes

| # | Sección | Cambio a aplicar |
|---|---|---|
| P-01 | **§2 Consolas y controles** | «Consolas iniciales: NES, SNES y Sega Genesis/Mega Drive» → **añadir Atari 2600** (4 consolas). Reconcilia §2 con §23.4/§25.1, que ya decían 4 |
| P-02 | **§9 Muestras y validación** | **Añadir:** cada muestra dura **2 segundos**; una muestra es una **ventana de 2 s resumida en un único vector de características** (mediana de los fotogramas válidos); si **se pierde el rostro durante esos 2 s, la muestra se invalida y se repite, sin contar como rechazo**; **aviso o cuenta regresiva antes de cada muestra** |
| P-03 | **§13.1 / §13.2 / §13.3 Control cuadrado** | «control cuadrado simple con **solo cuatro direcciones**» → **6 entradas: ↑ ↓ ← → + `A` (confirmar) + `Start` (pausa)**. Justificación: §22.6 exige gesto de pausa en todos los controles y el tres en raya necesita confirmación mantenida |
| P-04 | **§13.5 / §13.1 Minijuegos** | «el primer minijuego previsto es «La culebrita»» → **lista de 5: La culebrita, 2048, Sokoban, Pong, Tres en raya**. **El minijuego de plataformas queda explícitamente fuera de alcance** |
| P-05 | **§16 Pendientes** | **Retirar** el pendiente «Definir los criterios verificables de «probado y aprobado», «no verificado» e «incompatible»» → **resuelto** (ver P-06). **Mantener** los demás (umbrales, KNN vs alternativas, conflictos, datos compartidos) |
| P-06 | **§23.4 Catálogo** | **Añadir los 4 criterios de «Probado y aprobado»**: (1) licencia verificada, (2) arranque estable en el núcleo sin errores gráficos o de audio bloqueantes, (3) suficiencia de entradas ≤ 8 — se puede superar el primer nivel o pantalla completa con el control de referencia, (4) respuesta de control validada en menús y en partida, con pulsaciones cortas, mantenidas y combinaciones simultáneas mediante gestos calibrados |
| P-07 | **§22.2 Identificación de gestos** | «No se toma todavía una decisión sobre el vocabulario de nombres» → **RESUELTO**: MOVA **no define vocabulario de gestos**; durante la prueba muestra el **botón y la etiqueta escrita por el jugador**. Los gestos son libres por diseño y el sistema funciona desde el primer uso, sin Internet |
| P-08 | **§14 Principios de alcance** | **Añadir nota:** el principio de «no fijar tecnologías prematuramente» se usó hasta completar el análisis funcional; **el stack se cerró el 18-nov-2026** con la especificación v5 |
| P-09 | **§20 / §21 Estado del arte y MediaPipe/KNN** | Retirar MediaPipe y KNN de la lista de **candidatos**: pasan a **decididos** (con las reservas técnicas que constan en la especificación) |
| P-10 | **§8 Captura facial** | **Añadir:** mantener una entrada mientras el gesto se reconoce **es parte de la emulación normal en la v1** (no es un «modo» opcional); queda pendiente solo el modo de pulsación única y repetición automática |

## G.2 Sección nueva a añadir al MD (registro de decisiones de cierre)

Proposed como **§27 — Cierre de decisiones del 18 de noviembre de 2026**, con este contenido:

- **Stack tecnológico cerrado:** Python + **PySide6 (Qt 6)** + **MediaPipe Face Landmarker (lite)** + **KNN con evaluación independiente por botón** + **RetroArch** (núcleos `nes`, `snes9x`, `genesis_plus_gx`, `stella`) + inyección por **teclado → RetroPad con `SendInput`** (respaldo: control virtual ViGEm/XInput) + **SQLite** local + **Supabase** (PostgreSQL + Auth) + empaquetado con PyInstaller/Nuitka. **Presupuesto de recursos:** ≤ 150 MB en reposo, ≤ 250 MB jugando, ≤ 1 núcleo, < 30 % de CPU a 20 fps en 640×480, arranque < 3 s, latencia ≤ 120 ms.
- **Corrección de la arquitectura del reconocedor:** un KNN de clase única devuelve una sola etiqueta por fotograma y **haría imposible** el requisito de 3 acciones simultáneas. Por eso el reconocedor evalúa **cada botón por separado** y, si hubiera más de 3 activos, toma los 3 más fuertes.
- **3 barreras anti-falsos positivos:** zona muerta respecto a la pose neutral, umbral de similitud = sensibilidad general de la configuración, y filtro temporal de 2–3 fotogramas.
- **Backend:** Supabase. La **sesión única no es nativa**: se implementa con la tabla `active_sessions` verificada en cada operación con servidor. La separación entre cuentas se hace con **RLS por `user_id`**. Los **archivos de juego no se guardan en Supabase Storage**: se descargan de la ubicación administrada por el proyecto.
- **Licencia del proyecto: MIT.** **Publicación del código: GitHub.**
- **Modo «Jugar sin gestos»:** siempre visible en la pantalla previa; salta la prueba previa y **no abre la ventana de cámara**; confirmación ligera en línea; la partida se registra como «sin gestos» para las métricas.
- **Datos de la biometría:** se cifran localmente si es viable; nunca se sincronizan.
- **SMTP:** el plan gratuito de Supabase basta para desarrollo individual; para la ronda de evaluación con participantes se configura una clave gratuita de **Resend o Brevo** en *Settings → Auth → SMTP*.

## G.3 Cómo se aplicó (18-nov-2026)

1. El usuario dijo **«actualiza ya»**.
2. Se aplicaron P-01 … P-10 y se añadió §27 con el contenido de G.2.
3. Se actualizan el **estado** (fecha), la **sección 16 (pendientes)** y la **sección 17 (regla de actualización)** del MD.
4. Se registra el cambio en el **historial** del MD (§17.3: «Si reemplaza una decisión previa, registrar el cambio en el historial»).
5. Se anota en la especificación que **el MD y la especificación vuelven a estar alineados** y se cierra D-27.

## Nota final sobre "qué más necesito"

**Estado: la especificación funcional está CERRADA.** Las 4 consolas, los botones exactos de cada una, las 8 muestras × 2 s, el reconocimiento offline inmediato, el modo «Jugar sin gestos», los 4 criterios del catálogo, Windows 10/11 64 bits, PySide6 + MediaPipe + KNN + RetroArch, licencia MIT, Supabase, GitHub, control del prototipo de 6 entradas y los 5 minijuegos con sus reglas.

Quedan **tres asuntos abiertos**, ninguno de especificación bloqueante:

| # | Asunto | Quién lo resuelve | Estado |
|---|---|---|---|
| 1 | ~~Parche del Registro Maestro~~ (PARTE G) | — | **APLICADO** el 18-nov-2026 (§27 y §28 nuevas) |
| 2 | **Protocolo de evaluación** (tareas, repeticiones, instrumento, métricas) | Aplazado por decisión tuya hasta ver el sistema real funcionando | Aplazado |
| 3 | **Ajuste de los 600 ms** de pulsación mantenida | Se ajusta con datos de las pruebas | Parámetro |

